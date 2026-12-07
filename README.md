# Gemma 4 inference snap
[![gemma4](https://snapcraft.io/gemma4/badge.svg)](https://snapcraft.io/gemma4)

Gemma 4 E4B is Google's efficient multimodal instruction-tuned model with vision capabilities.

Use this snap to quickly install an optimized environment for local inference with Gemma 4.

The snap includes the following hardware-optimized inference engines:

* cpu: CPU-optimized for workstations
* nvidia-gpu: CUDA-optimized for workstation GPUs
* amd-gpu: ROCm-optimized for workstation GPUs
* intel-cpu: Optimized for Intel CPUs using OpenVINO Model Server
* intel-gpu: Optimized for Intel GPUs using OpenVINO Model Server
* intel-onemkl: Intel CPU-optimized for workstations using oneMKL (experimental)
* vulkan: Optimized for generic AMD and Intel GPUs (experimental)

The most suitable engine is automatically selected based on the available hardware.

#### Install
```shell
sudo snap install gemma4
```

#### Run
```shell
gemma4
```

> [!TIP]
> Some accelerators require extra [drivers](https://documentation.ubuntu.com/inference-snaps/how-to/setup/drivers/) to be usable with this snap.

## Resources

📚 **[Documentation](https://documentation.ubuntu.com/inference-snaps/)**, learn how to use inference snaps

💬 **[Discussions](https://github.com/canonical/inference-snaps/discussions)**, ask questions and share ideas

🐛 **[Issues](https://github.com/canonical/inference-snaps/issues)**, report bugs and request features

## Build and install from source

Clone the repo:
```shell
git clone https://github.com/canonical/gemma4-snap
cd gemma4-snap
```

Initialize the development environment:
```shell
make init
```

Build and install snap:
```shell
make build
make install
```

### Qualifying the split 12B OpenVINO model (amd64)

`gemma4-12b-ov` is selectable on `intel-cpu`; E4B remains the default. To expose 12B on `intel-gpu` for qualification, run `touch enable-split-ov` before `make build` (clean the `engines` part if reusing an existing build). `make init` downloads the pinned 12B OpenVINO checkout; `make download-model-12b-ov` fetches just that model. OVMS 2026.4.1 matches the upstream Unified model export.

The download target splits `openvino_language_model.bin` into two equal shards and removes the original. `model-12b-int4-ov-1-of-2` contains the first shard and all supporting model files; `model-12b-int4-ov-2-of-2` contains only the second shard. `make build` checks the packed component sizes and streams the shards in order to verify the original SHA-256. At runtime, `modelctl` exposes the shards as one read-only FUSE file without writing joined weights to disk.

The staged chat template joins three adjacent string literals in an error message so OVMS's minja parser accepts it. The downloaded template is left unchanged.

On a dedicated test device, install the parent and matching components together, then:

```shell
sudo snap connect gemma4:fuse-support
sudo snap connect gemma4:fuse-unmount
sudo gemma4 use-engine intel-cpu --assume-yes
sudo gemma4 use-model gemma4-12b-ov --assume-yes
sudo snap restart gemma4.server
sudo snap logs -n=50 gemma4.server
python3 packaging/check-split-inference.py
```

Only `gemma4.server` uses these plugs. `fuse-support` allows mounting; `fuse-unmount` grants the `umount2` permission for paths matching `$SNAP_COMMON/modelctl/fuse/mount-[0-9]*`. Start the service after connecting the plugs so it picks up the new permissions. `modelctl` keeps the mount live while OVMS runs and removes it on shutdown. Automatic connections require Store approval.

Do not promote this variant on a file checksum alone: verify real text and vision inference on both Intel engines under strict confinement, including after a service restart and refresh/revert. To roll back the selection, use `sudo gemma4 use-model gemma4-e4b-ov --assume-yes`.
