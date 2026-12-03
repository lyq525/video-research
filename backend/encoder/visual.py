"""可解释的传统视觉特征抽取器（无预训练大模型、纯 CPU、确定性输出）。

特征设计遵循"手工视觉线索 → 语义概念"的可解释路线：
  颜色直方图 + 空间布局   → 场景色调（沙滩/森林/雪/夜色）
  多尺度方向能量（GIST 近似） → 场景结构（室内/山景/城市）
  局部二值模式 + 边缘密度  → 纹理（草地/水面/木材）
  帧差 / 相位相关 / 运动方向 → 动作强度与方向（奔跑/运动/车流）
  显著性 + Haar 人脸        → 主体位置与"有人"线索
  构图统计                 → 天空/绿色/肤色占比

所有特征按"语义块"分别 L2 归一化后加权拼接，再接总归一化，
使得不同量纲的线索可比较，也便于在报告中解释每个块的贡献。
"""

from __future__ import annotations

from typing import Callable

import math

import cv2
import numpy as np

_BLOCK_WEIGHTS = {
    "color": 1.0,
    "layout": 0.6,
    "colorfulness": 0.5,
    "structure": 1.0,
    "texture": 0.8,
    "saliency": 0.6,
    "person": 0.6,
    "composition": 0.8,
    "motion": 0.9,
}


class VisualFeatureExtractor:
    """单帧空间特征 + 帧间运动特征。"""

    name = "handcrafted-v1"

    def __init__(self, frame_size: int = 224) -> None:
        self.frame_size = frame_size

    # ------------------------------------------------------------------ API
    MOTION_DIM = 23

    @property
    def spatial_dim(self) -> int:
        return 8 * 4 * 4 + 27 + 1 + 384 + 12 + 7 + 3 + 4  # 566

    @property
    def dim(self) -> int:
        return self.spatial_dim + self.MOTION_DIM  # 589

    def extract_video(
        self,
        path: str,
        n_frames: int = 8,
        *,
        collect_frames: bool = True,
        on_progress: "Callable[[float], None] | None" = None,
    ) -> tuple[np.ndarray, np.ndarray, dict, list[np.ndarray]]:
        """顺序解码并按均匀时间点抽帧。

        顺序解码（而不是随机 seek）有两个好处：
        - 运动特征来自真实相邻帧，语义可靠；
        - 对关键帧索引损坏的 MP4 更稳健。
        """
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            raise ValueError("无法打开视频文件")
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if total <= 0 or fps <= 0:
            cap.release()
            raise ValueError("视频元数据不可用（帧数或帧率无效）")

        n_frames = max(2, min(n_frames, total))
        targets = np.linspace(0, total - 1, n_frames).astype(int).tolist()
        target_set = set(targets)
        target_index = {value: i for i, value in enumerate(targets)}

        features = np.zeros((n_frames, self.dim), dtype=np.float32)
        times = np.zeros((n_frames,), dtype=np.float32)
        collected: list[np.ndarray] = []
        prev_small: np.ndarray | None = None
        got = 0
        frame_no = 0
        while got < n_frames:
            ok, frame = cap.read()
            if not ok:
                break
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            small = cv2.resize(gray, (128, 128), interpolation=cv2.INTER_AREA)
            if frame_no in target_set:
                motion = self._motion_features(prev_small, small)
                features[target_index[frame_no]] = self.extract_frame(frame, motion)
                times[target_index[frame_no]] = frame_no / fps
                if collect_frames:
                    collected.append(cv2.resize(frame, (self.frame_size, self.frame_size), interpolation=cv2.INTER_AREA))
                got += 1
                if on_progress is not None:
                    on_progress(min(1.0, got / n_frames))
            prev_small = small
            frame_no += 1
        cap.release()

        if got == 0:
            raise ValueError("无法解码任何帧")
        features = features[:got]
        times = times[:got]
        return features, times, {"fps": fps, "frame_count": total, "sampled": got}, collected[:got]

    def extract_frame(self, frame_bgr: np.ndarray, motion: np.ndarray | None = None) -> np.ndarray:
        frame = cv2.resize(frame_bgr, (self.frame_size, self.frame_size), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        blocks = [
            ("color", self._color_hist(frame)),
            ("layout", self._color_layout(frame)),
            ("colorfulness", self._colorfulness(frame)),
            ("structure", self._structure(gray)),
            ("texture", self._texture(gray)),
            ("saliency", self._saliency(gray)),
            ("person", self._person_cues(frame)),
            ("composition", self._composition(frame)),
            ("motion", self._motion_features(None, cv2.resize(gray, (128, 128), interpolation=cv2.INTER_AREA))
             if motion is None else motion),
        ]
        parts = []
        for name, vec in blocks:
            vec = np.asarray(vec, dtype=np.float32).ravel()
            norm = float(np.linalg.norm(vec))
            if norm > 1e-8:
                vec = vec / norm
            parts.append(vec * _BLOCK_WEIGHTS[name])
        out = np.concatenate(parts).astype(np.float32)
        norm = float(np.linalg.norm(out))
        return out / norm if norm > 1e-8 else out

    # ------------------------------------------------------------- 特征块
    @staticmethod
    def _color_hist(frame: np.ndarray) -> np.ndarray:
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1, 2], None, [8, 4, 4], [0, 180, 0, 256, 0, 256])
        hist = hist.astype(np.float32).ravel()
        total = float(hist.sum())
        return hist / total if total > 0 else hist

    @staticmethod
    def _color_layout(frame: np.ndarray) -> np.ndarray:
        small = cv2.resize(frame, (48, 48), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
        cells = []
        for row in range(3):
            for col in range(3):
                cell = small[row * 16 : (row + 1) * 16, col * 16 : (col + 1) * 16]
                cells.append(cell.reshape(-1, 3).mean(axis=0))
        return np.concatenate(cells)

    @staticmethod
    def _colorfulness(frame: np.ndarray) -> np.ndarray:
        b, g, r = cv2.split(frame.astype(np.float32))
        rg = np.abs(r - g)
        yb = np.abs(0.5 * (r + g) - b)
        std_root = math.sqrt(float(rg.std() ** 2 + yb.std() ** 2))
        mean_root = math.sqrt(float(rg.mean() ** 2 + yb.mean() ** 2))
        return np.array([std_root + 0.3 * mean_root], dtype=np.float32)

    def _structure(self, gray: np.ndarray) -> np.ndarray:
        """多尺度梯度方向能量，近似 GIST，用于刻画场景布局。"""
        out: list[np.ndarray] = []
        for size in (128, 64, 32):
            img = cv2.resize(gray, (size, size), interpolation=cv2.INTER_AREA).astype(np.float32)
            gx = cv2.Sobel(img, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(img, cv2.CV_32F, 0, 1, ksize=3)
            magnitude = np.sqrt(gx * gx + gy * gy)
            angle = np.arctan2(gy, gx) % np.pi
            bins = np.minimum((angle / np.pi * 8).astype(np.int32), 7)
            cells = 4
            cell_size = size // cells
            feat = np.zeros((cells * cells, 8), dtype=np.float32)
            for row in range(cells):
                for col in range(cells):
                    m = magnitude[row * cell_size : (row + 1) * cell_size,
                                  col * cell_size : (col + 1) * cell_size]
                    b = bins[row * cell_size : (row + 1) * cell_size,
                             col * cell_size : (col + 1) * cell_size]
                    idx = row * cells + col
                    np.add.at(feat[idx], b.ravel(), m.ravel())
            feat = np.sqrt(feat)  # 压缩强边缘的主导性
            out.append(feat.ravel())
        return np.concatenate(out)

    @staticmethod
    def _texture(gray: np.ndarray) -> np.ndarray:
        img = cv2.resize(gray, (128, 128), interpolation=cv2.INTER_AREA).astype(np.uint8)
        center = img[1:-1, 1:-1].astype(np.int16)
        code = np.zeros_like(center, dtype=np.uint8)
        neighbours = [
            img[:-2, :-2], img[:-2, 1:-1], img[:-2, 2:], img[1:-1, 2:],
            img[2:, 2:], img[2:, 1:-1], img[2:, :-2], img[1:-1, :-2],
        ]
        for bit, neigh in enumerate(neighbours):
            code |= ((neigh.astype(np.int16) >= center).astype(np.uint8) << bit)
        hist = np.bincount(code.ravel(), minlength=256).astype(np.float32)
        uniform = np.zeros(10, dtype=np.float32)
        mapping = _UNIFORM_LBP_MAP
        np.add.at(uniform, mapping, hist)
        uniform /= max(1.0, float(uniform.sum()))
        edges = cv2.Canny(img, 80, 160)
        edge_density = float((edges > 0).mean())
        return np.concatenate([uniform, [edge_density, float(edges.mean() / 255.0)]])

    @staticmethod
    def _saliency(gray: np.ndarray) -> np.ndarray:
        small = cv2.resize(gray, (64, 64), interpolation=cv2.INTER_AREA).astype(np.float32)
        spectrum = np.fft.fft2(small)
        amplitude = np.abs(spectrum)
        log_amp = np.log(amplitude + 1e-8)
        phase = np.angle(spectrum)
        averaged = cv2.blur(log_amp, (3, 3))
        residual = np.exp(log_amp - averaged)
        sal = np.abs(np.fft.ifft2(residual * np.exp(1j * phase)))
        sal = cv2.GaussianBlur(sal.astype(np.float32), (9, 9), 2.0)
        sal = (sal - float(sal.mean())) / (float(sal.std()) + 1e-6)
        mask = sal > 2.0
        total = float(mask.sum())
        if total > 0:
            ys, xs = np.nonzero(mask)
            cx = float(xs.mean()) / 64.0
            cy = float(ys.mean()) / 64.0
            area = total / (64.0 * 64.0)
        else:
            cx = cy = area = 0.0
        return np.array(
            [float(sal.mean()), float(sal.std()), float(sal.max()), area, cx, cy, float(mask.any())],
            dtype=np.float32,
        )

    @staticmethod
    def _person_cues(frame: np.ndarray) -> np.ndarray:
        """基于肤色区域的"可能有人"线索（无需人脸级联文件，离线可复现）。

        局限：肤色检测受光照影响，因此权重较低，只作为辅助线索；
        动作/场景线索由运动、结构与颜色块承担。
        """
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        h, s, v = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
        mask = ((h < 25) & (s > 45) & (s < 190) & (v > 60)).astype(np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        area = float(mask.mean())
        top_half = float(mask[: frame.shape[0] // 2].mean())
        count, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        blobs = 0
        for index in range(1, count):
            if stats[index, cv2.CC_STAT_AREA] > 0.002 * mask.size:
                blobs += 1
        return np.array([area, top_half, min(blobs, 5) / 5.0], dtype=np.float32)

    @staticmethod
    def _composition(frame: np.ndarray) -> np.ndarray:
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        h, s, v = hsv[:, :, 0].astype(np.float32), hsv[:, :, 1].astype(np.float32), hsv[:, :, 2].astype(np.float32)
        top = slice(0, frame.shape[0] // 4)
        bottom = slice(frame.shape[0] * 3 // 4, frame.shape[0])
        sky = float(((v[top] > 140) & (s[top] < 110) & (h[top] > 85) & (h[top] < 130)).mean())
        green = float(((h > 35) & (h < 90) & (s > 60) & (v > 40)).mean())
        skin = float(((h < 25) & (s > 40) & (s < 180) & (v > 60)).mean())
        horizon = float(np.abs(v[top].mean() - v[bottom].mean()) / 255.0)
        return np.array([sky, green, skin, horizon], dtype=np.float32)

    @staticmethod
    def _motion_features(prev: np.ndarray | None, current: np.ndarray) -> np.ndarray:
        if prev is None:
            return np.zeros(VisualFeatureExtractor.MOTION_DIM, dtype=np.float32)
        prev_f = prev.astype(np.float32)
        cur_f = current.astype(np.float32)
        diff = np.abs(cur_f - prev_f)
        grid = np.zeros((3, 3), dtype=np.float32)
        for row in range(3):
            for col in range(3):
                cell = diff[row * 42 : (row + 1) * 42 if row < 2 else 128,
                            col * 42 : (col + 1) * 42 if col < 2 else 128]
                grid[row, col] = float(cell.mean()) / 255.0
        flat = np.array([float(diff.mean()) / 255.0, float(diff.std()) / 255.0, float(diff.max()) / 255.0])
        shift = np.zeros(3, dtype=np.float32)
        try:
            (dx, dy), response = cv2.phaseCorrelate(prev_f, cur_f)
            shift = np.array([np.clip(dx / 16.0, -1, 1), np.clip(dy / 16.0, -1, 1), float(response)], dtype=np.float32)
        except cv2.error:
            pass
        gx = cv2.Sobel(cur_f, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(cur_f, cv2.CV_32F, 0, 1, ksize=3)
        angle = np.arctan2(gy, gx) % np.pi
        weight = diff
        bins = np.minimum((angle / np.pi * 8).astype(np.int32), 7)
        hist = np.bincount(bins.ravel(), weights=weight.ravel(), minlength=8).astype(np.float32)
        hist /= max(1e-6, float(hist.sum()))
        return np.concatenate([grid.ravel(), flat, shift, hist]).astype(np.float32)

def _build_uniform_lbp_map() -> np.ndarray:
    mapping = np.zeros(256, dtype=np.int32)
    for value in range(256):
        bits = [(value >> i) & 1 for i in range(8)]
        transitions = sum(bits[i] != bits[(i + 1) % 8] for i in range(8))
        mapping[value] = sum(bits) if transitions <= 2 else 9
    return mapping


_UNIFORM_LBP_MAP = _build_uniform_lbp_map()