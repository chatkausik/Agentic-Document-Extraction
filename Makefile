.PHONY: install samples api ui pipeline test clean

install:
	pip install -r requirements.txt

samples:
	python scripts/generate_sample_pdfs.py

api:
	uvicorn app.api.main:app --reload --host 127.0.0.1 --port 8000

ui:
	streamlit run ui/streamlit_app.py

pipeline:
	python -m app.core.pipeline

test:
	pytest -q tests/

clean:
	rm -rf app/storage/documents/* app/storage/parsed/* \
	       app/storage/schemas/* app/storage/extractions/* \
	       app/storage/reports/*
