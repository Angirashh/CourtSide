# Build from the backend/ directory, not this one:
#   docker build -f scheduler_lambda/Dockerfile -t courtside-scheduler .
# (run from inside backend/) -- this image needs to COPY sibling app/services/* packages, so
# the build context has to be backend/ itself.
FROM public.ecr.aws/lambda/python:3.11

COPY scheduler_lambda/requirements-lambda.txt .
# --only-binary forces pip to pick a version every dependency actually ships a wheel for on
# this platform, rather than resolving the newest release on PyPI and falling back to a
# from-source build this minimal image has no compiler for (hit in practice: pip's default
# resolver picked a numpy release with no aarch64 manylinux wheel yet).
RUN pip install -r requirements-lambda.txt --no-cache-dir --only-binary=:all:

# app and app.services are namespace packages in the main repo (no __init__.py there) -- made
# explicit here so this image's import path (app.services.schedule_job.compute) is identical
# to backend/app/'s, with zero code changes between the two.
RUN mkdir -p app/services && touch app/__init__.py app/services/__init__.py

# Only the three packages the pure computation actually touches (docs/deployment_aws.md
# WI-3) -- no app/api, app/db, app/core here, and no FastAPI/SQLAlchemy/pandas in this image
# at all (see requirements-lambda.txt above and tests/test_lambda_package_isolation.py, which
# proves this import graph never needs them).
COPY app/services/fixture_engine app/services/fixture_engine
COPY app/services/scheduling_engine app/services/scheduling_engine
COPY app/services/schedule_job app/services/schedule_job

COPY scheduler_lambda/handler.py .

CMD ["handler.handler"]
