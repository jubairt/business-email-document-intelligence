# Document Intelligence System

Simple, flat Python architecture for the Email-to-Answer Document Intelligence System.

## Modules
- `app.py`: Streamlit interface.
- `main.py`: Connects and coordinates the complete processing pipeline.
- `email_processor.py`: Reads emails and extracts attachments.
- `document_processor.py`: PDF rendering, OCR, and extraction.
- `chunker.py`: Semantic chunking and preservation of document structure.
- `database.py`: PostgreSQL storage and readback.
- `search.py`: Local embeddings, FAISS, and keyword retrieval.
- `answer.py`: Gemini API question answering, citations, and verification.
- `security.py`: Windows Defender integration.
- `config.py`: Application configuration.
