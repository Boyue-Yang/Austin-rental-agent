# Hugging Face Space (Docker SDK) for the Rental Insight API: Boyue's agent + site/server.py.
# The database and review index are NOT in this repo: start.py downloads them from a private HF dataset
# (DATA_REPO, read with the HF_TOKEN secret) so the scraped reviews are not published with the Space.
FROM python:3.12-slim

RUN useradd -m -u 1000 user
ENV HOME=/home/user PATH=/home/user/.local/bin:$PATH HF_HOME=/home/user/.cache/huggingface PYTHONUNBUFFERED=1
WORKDIR /home/user/app

RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir openai python-dotenv numpy pandas sentence-transformers huggingface_hub

# WORKDIR is created as root; hand it to the app user so start.py can create data/ and download into it
RUN mkdir -p /home/user/app/data && chown -R user:user /home/user/app
USER user
# bake the query encoder into the image so the first question is not slowed by a model download
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-base-en-v1.5')"

COPY --chown=user . .
EXPOSE 7860
CMD ["python", "start.py"]
