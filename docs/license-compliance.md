# License compliance

Before any real provider is enabled, verify the exact base model, adapter, accelerator, optional
ControlNet revisions, redistribution terms, use restrictions, and attribution requirements. Keep
the review evidence with the deployment release. Apache-2.0 code around a model does not override
the model's own license.

The candidate revisions, upstream model-card/license URLs, selected filenames, byte sizes, and
published LFS SHA-256 values are pinned in `config/model-manifest.yaml`. The preparation command
prints those review URLs and refuses downloads unless the deployment owner supplies the explicit
license-acceptance flag. That flag is operational evidence only; the owner remains responsible for
determining whether the intended use and redistribution comply with each term.

Do not incorporate SplitFlux or InstantStyle-Plus repository code without a repository-level
license. Layered IP-Adapter scaling should be implemented through documented Diffusers interfaces.
