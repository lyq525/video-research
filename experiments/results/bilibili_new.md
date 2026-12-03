# B 站已下载视频：新信号对照

> 7 段视频，仅本地测试；按概念标签判定，未写入主库。

| 配置 | Hit@1 | Recall@3 | MRR |
|---|---|---|---|
| visual | 0.200 | 0.800 | 0.483 |
| title | 1.000 | 0.900 | 1.000 |
| CLIP | 0.800 | 0.900 | 0.867 |
| OCR | 0.600 | 0.600 | 0.729 |
| visual+CLIP | 0.400 | 0.900 | 0.667 |
| visual+OCR | 0.600 | 0.600 | 0.733 |
| visual+title | 1.000 | 1.000 | 1.000 |
| title+CLIP | 1.000 | 1.000 | 1.000 |
| visual+title+CLIP | 1.000 | 1.000 | 1.000 |
| visual+title+CLIP+OCR | 1.000 | 1.000 | 1.000 |

## 每段视频

| 概念 | 标题 | 时长 | 有音轨 | OCR 文本（截断） |
|---|---|---|---|---|
| badminton | 学习一下高手的高远球对拉 | 56s | 否 | 'mLliLi 20哥本哈根世保器训随场买录 uLdiL_ili 203哥本哈根世保器训练场买录 K' |
| badminton | 国家健将被桃田打笑了 | 47s | 否 | '羽夜用火L山_山 国家健将被桃围打笑了 SpertsLight 七大海 夜大L山山' |
| beach | 海浪 浪花 海边 水 音效 (HQ) | 38s | 否 | 'Waves SOUNDEFFECT Waves SOUNDEFFECT' |
| basketball | “宙斯嘉年华昨日到场嘉宾、众星云集”#篮球#coke#篮球比赛 #女生#女生#椰子 #周楷恒#篮球 #热血篮球季 #篮球比赛 #美女#篮球#校园#女生#校园篮球 | 29s | 否 | '东北预流庞博文压轴出场公 宙斯大嫂与观众互动' |
| basketball | 邯郸篮球回放：麦没关，全场都太能整了 | 18s | 否 | 'LdL 幸福 好运+1 1 快乐+1 人 翼动人心 爱了 aosa1123 LdiLli 幸福 +1 好运+1 快乐+1 太放 克风 爱节' |
| coffee | #家用咖啡机打奶泡教程#德龙家用咖啡机_德龙家用咖啡机打奶泡教程。此次打奶泡全程46秒，奶泡绵密，可以练习多杯拉花。如果只做一杯咖啡拉花，建议打奶泡时长可以缩短 | 46s | 否 | 'EC 开始蒸汽棒嘴只接邮 奶表面， 开始进 开始蒸汽棒嘴只接触生 奶表面， 开始进' |
| yoga | 瑜伽打卡，一字马练习，半神猴式，一分钟 | 74s | 否 | '' |

## 部署配置逐查询

### badminton / 打羽毛球

1. BV1rpW368EFm · badminton · 0.245
2. BV196421G7qV · badminton · 0.221
3. BV1SWyhzPEWo · basketball · 0.18
4. BV1X1W46fEiX · yoga · 0.17
5. BV1zknd6CEQ8 · basketball · 0.151
6. BV1o4yzzAEWs · coffee · 0.104
7. BV1sR4y1t7Rg · beach · 0.073

### basketball / 打篮球

1. BV1SWyhzPEWo · basketball · 0.328
2. BV1zknd6CEQ8 · basketball · 0.284
3. BV196421G7qV · badminton · 0.267
4. BV1rpW368EFm · badminton · 0.224
5. BV1X1W46fEiX · yoga · 0.138
6. BV1o4yzzAEWs · coffee · 0.078
7. BV1sR4y1t7Rg · beach · 0.071

### beach / 海边日落

1. BV1sR4y1t7Rg · beach · 0.253
2. BV1o4yzzAEWs · coffee · 0.119
3. BV1SWyhzPEWo · basketball · 0.116
4. BV1zknd6CEQ8 · basketball · 0.094
5. BV196421G7qV · badminton · 0.092
6. BV1X1W46fEiX · yoga · 0.085
7. BV1rpW368EFm · badminton · 0.071

### coffee / 咖啡

1. BV1o4yzzAEWs · coffee · 0.454
2. BV1X1W46fEiX · yoga · 0.139
3. BV1zknd6CEQ8 · basketball · 0.08
4. BV1sR4y1t7Rg · beach · 0.068
5. BV1SWyhzPEWo · basketball · 0.057
6. BV196421G7qV · badminton · 0.053
7. BV1rpW368EFm · badminton · 0.046

### yoga / 瑜伽

1. BV1X1W46fEiX · yoga · 0.319
2. BV196421G7qV · badminton · 0.218
3. BV1SWyhzPEWo · basketball · 0.147
4. BV1rpW368EFm · badminton · 0.121
5. BV1zknd6CEQ8 · basketball · 0.111
6. BV1o4yzzAEWs · coffee · 0.107
7. BV1sR4y1t7Rg · beach · 0.072
