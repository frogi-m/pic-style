# ADR 0001: Provider boundary and local execution

Status: accepted

The public Skill contract is model-neutral. Model packages may only be imported below the provider
layer or by isolated benchmark/model-preparation scripts. The API queues job IDs and never passes
raw model objects.

For zero-GPU development, `inprocess` is an explicit Fake-only queue backend. It preserves the
asynchronous HTTP contract while keeping onboarding small. `celery` is the deployment backend and
runs separately from the API. Selecting a non-Fake provider with the in-process backend is rejected.
