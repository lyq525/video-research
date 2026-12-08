PYTHON ?= python3
.PHONY: install fetch import train reindex serve test cov eval docker clean bili doctor offline-test compare frontend

install:
	$(PYTHON) -m pip install -r requirements.txt

fetch:
	$(PYTHON) scripts/fetch_corpus.py --per-concept 6 --resolution 360

import:
	$(PYTHON) scripts/import_corpus.py

train:
	@test "$(VIDSCOPE_ENCODER)" = local || (echo 'Legacy only: set VIDSCOPE_ENCODER=local explicitly'; exit 1)
	$(PYTHON) scripts/train_model.py --cv

reindex:
	$(PYTHON) scripts/reindex.py

serve:
	$(PYTHON) -m uvicorn backend.main:app --host 127.0.0.1 --port 8000

test:
	PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 $(PYTHON) -m pytest -q

cov:
	PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 $(PYTHON) -m pytest -q --cov=backend --cov-report=term-missing

bili:
	$(PYTHON) scripts/import_corpus.py --manifest data/external/bilibili/manifest.json
	$(PYTHON) scripts/reindex.py

eval:
	$(PYTHON) -m experiments.eval_retrieval --help

doctor:
	$(PYTHON) -m scripts.doctor

offline-test:
	PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 $(PYTHON) -m pytest tests/unit --ignore=tests/unit/test_security.py -ra

compare:
	$(PYTHON) -m scripts.compare_retrieval --backend numpy

frontend:
	cd frontend && npm test && npm run build

docker:
	docker compose up --build

clean:
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
