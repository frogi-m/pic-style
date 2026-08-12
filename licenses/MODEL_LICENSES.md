# Model licenses

No model weights are distributed with this repository.

Pinned candidate records requiring human approval before weight download:

| Component | Candidate | Expected license | Revision | Enabled |
|---|---|---|---|---|
| Base | stabilityai/stable-diffusion-xl-base-1.0 | OpenRAIL++; review required | `462165984030d82259a11f4367a4eed129e94a7b` | candidate only |
| Style adapter | h94/IP-Adapter SDXL ViT-H | Apache-2.0; review weight card | `018e402774aeeddd60609b4ecdb7e298259dc729` | candidate only |
| Preview | latent-consistency/lcm-lora-sdxl | OpenRAIL++; review model card | `a18548dd4956b174ec5b0d78d340c8dae0a129cd` | candidate only |
| Experimental structure | xinsir/controlnet-tile-sdxl-1.0 | Apache-2.0; review weight card | `1ae8d9529efe58f7362a987363ff86a7904dc84f` | disabled |

The exact review URLs and file digests are maintained in `config/model-manifest.yaml`. A pinned
revision is provenance evidence, not proof that a deployment owner has accepted the license.
