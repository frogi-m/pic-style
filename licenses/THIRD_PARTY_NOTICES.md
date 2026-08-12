# Third-party notices

Runtime framework dependencies include FastAPI, Pydantic, SQLAlchemy, Alembic, Redis client,
HTTPX, Uvicorn, and tooling under permissive licenses; Celery is BSD-3-Clause, Pillow uses its
MIT-CMU/HPND lineage, Prometheus client is Apache-2.0, and optional
Diffusers/Transformers/PEFT are Apache-2.0. The lock/resolution used for a release must be scanned and appended here before
distribution. This notice is not a substitute for the dependency license texts.

The optional S3 runtime uses boto3/botocore under Apache-2.0. The local Compose environment pins
MinIO Server and MinIO Client (`mc`), both distributed under GNU AGPLv3; they are development
infrastructure and are not incorporated into the Python service binaries.
