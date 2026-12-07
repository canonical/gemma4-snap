# Implementation plan: ship a >5 GB OpenVINO weights file in `gemma4`

**Decision:** Split only the oversized `.bin` into ordered raw byte ranges at build time. Ship the ranges in standard snap components. A read-only FUSE service in `gemma4` exposes the original filename and contents to the existing OpenVINO Model Server (OVMS). Do not modify the IR XML, patch OVMS, or concatenate the ranges into a writable file on the device.

**Release gate:** An unmodified OVMS, launched through `gemma4.server` under strict confinement, must load a real model with an individual `.bin` over 5 GB and complete inference without creating a merged weights file. A successful mount, `stat`, or checksum alone is not sufficient.

## What exists today

The installed `gemma4` revision 379 (`2.0.0-rc.1+888f3c3`, `core24`) is the baseline inspected for this plan. Check the equivalent source or generation templates in [canonical/gemma4-snap](https://github.com/canonical/gemma4-snap) before editing; paths below describe the **installed layout**.

| Integration point | What to keep or change |
|---|---|
| `models/gemma4-e4b-ov/model.yaml` | Today, two components supply **whole files**. `modelctl` lays out symlinks under `$MODEL_DIR`, and `MODEL_PATH` points there. Preserve that pattern for XML, tokenizer, vision, configuration, and any weights that already fit. |
| `bin/server.sh` and `engines/intel-{cpu,gpu}/server` | Keep model and engine selection. OVMS needs the **model directory**, not a path to the split `.bin`. For a split model, change the target of the affected file's layout entry, not the OVMS model format. |
| `$SNAP_COMPONENTS` | Already set to `/snap/$SNAP_INSTANCE_NAME/components/$SNAP_REVISION`. Resolve the manifest's component names against this revision-specific root, not `current` or a glob of installed revisions. |

The E4B model is a useful control: its installed `openvino_language_model.bin` is 2,738,063,913 bytes. It does **not** require byte splitting. Force smaller chunks for an integration test before enabling the feature for a new, larger model.

## 1. Prove the file interface before porting it

The [prototype](../component-view/main.go) on `core26` verified the component data in-process and mounted a file visible to a second confined app. That app could `stat` the correct size, but `open` returned `ENOTSUP`: the prototype's `modelNode` lacks go-fuse's `NodeOpener`.

Implement read-only `Open` first: accept `O_RDONLY`, reject write access, and use cached I/O rather than `FOPEN_DIRECT_IO` so read-only `mmap` works. Rebuild and run `test-component-view.probe --full` against the mounted path. Then repeat from the **root consumer service** on the target `core24` base, kernel and snapd. Do not treat the separate `map` command as proof: it maps the components into its own process and does not provide a file to OVMS.

## 2. Package an immutable model set

1. Pin the source model revision. Inventory every file in its IR directory and identify which individual `.bin` files exceed the delivery limit. Preserve their exact names and relative paths.
2. Stream each oversized file into 4 GiB chunks (4,294,967,296 bytes), with a possibly shorter last chunk. A split may fall inside a tensor: byte offsets seen by OVMS do not change. Put one chunk in each named component, for example `model-<variant>-ov-lang-001`. Leave the original out of **all** final artifacts. Use the [prototype packer](../scripts/pack-component-view.py) as a reference for the byte slicing, not as a replacement for the `gemma4` release pipeline.
3. Generate a manifest in signed snap content. Record the model revision, each virtual relative filename, original length and SHA-256, and an **ordered** list of component name, relative chunk path, byte length, and SHA-256. Support more than one oversized `.bin` without changing the model layout. Declare all required components in the snap recipe and in the selected model's `components` list so `modelctl` acquires the complete set.
4. In CI, stream the packaged chunks back in manifest order and compare the size and SHA-256 with the source. Check the **final packed size** of every `.comp` against the Store limit (use `< 5,000,000,000` bytes as a conservative guard). Inspect the parent snap and sidecar components for accidentally included original weights. Publish the compatible parent and component revisions together.

## 3. Expose only the missing files to OVMS

Add a small foreground `gemma4.model-fs` daemon to the parent snap. Give **only that daemon** the `fuse-support` plug. Mount read-only below `$SNAP_DATA`, for example `$SNAP_DATA/model-views/<model-id>/`. Use a service-owned mountpoint and expose only manifest-listed regular files, with no arbitrary path passthrough. For root OVMS in the same snap, start with a root-owned FUSE mount **without `allow_other`**; confirm the actual OVMS identity and namespace on the device before broadening access.

For each virtual file, open its chunks read-only, verify their types and lengths, and keep the descriptors open for the mount's lifetime. Use 64-bit lengths and offsets. A read at offset `P` finds the chunk containing `P` and continues into subsequent chunks until satisfied or at logical EOF. Return an I/O error for an unexpected short backing read. Reject missing pieces, duplicate entries, unsafe paths and inconsistent lengths before reporting readiness. Use full hashing in CI and for explicit diagnostics rather than adding a full-model scan to every startup.

For example, the model layout should resolve these two sibling names:

| OVMS opens | Layout target |
|---|---|
| `$MODEL_DIR/openvino_language_model.xml` | Existing symlink to the unchanged XML in its model component |
| `$MODEL_DIR/openvino_language_model.bin` | New symlink to `$SNAP_DATA/model-views/<model-id>/openvino_language_model.bin` |

Leave `MODEL_PATH=$MODEL_DIR`. Verify the layout generator expands the proposed target and that the link resolves **inside the context created by `modelctl run`**. Keep runtime caches in their configured writable locations, not in the read-only view.

## 4. Coordinate model selection, refresh and failure

| Event | Required behavior |
|---|---|
| Start or select model | Only split OpenVINO variants depend on the helper. Install/select their components first. Wait with a timeout for a successful open and boundary read **from the consumer context** before launching OVMS. A systemd “started” notification alone is insufficient. Other engines and unsplit models must still start without the plug or chunks. |
| Missing plug or incomplete set | Fail the selected split model promptly. Log model ID, snap revision, missing component or mount error, and the remediation (for the plug: `sudo snap connect gemma4:fuse-support`). Arrange Store auto-connection approval or document provisioning before shipping unattended devices. Never silently fall back to writing a merged file. |
| Switch, stop, refresh or revert | Stop/drain OVMS before unmounting: `mmap` can fault in new pages throughout inference. Unmount the old view, resolve the selected revision's manifest and chunks, then mount, probe and restart. Test component-only changes as well as parent refreshes; never serve a mixture of revisions. |
| Helper dies during inference | Treat the running model as unhealthy. Stop the consumer, clean up the stale mount, remount and re-probe before restart. Do not assume an existing mapping recovers when the daemon returns. |

## 5. Acceptance checklist and rollout

- **Byte accuracy:** Test reads on either side of and across every boundary, at offset `2^32` and above, at the last byte, and at EOF. Compare `pread`, mapped bytes, and the full mounted-file hash against the original. Include concurrent reads and a failed start with one missing or truncated piece.
- **Actual inference:** Force-split the known E4B weights and compare a fixed text request with the unsplit deployment using the same engine and decoding settings. Exercise a vision request if the model advertises vision. Repeat with the target >5 GB file on each supported Intel CPU/GPU path; verify the intended OVMS model served the request, not the fallback server.
- **Device cost:** Measure cold model-load time, peak RAM, sustained generation rate, and writable disk before/after against an unsplit baseline. Distinguish OVMS caches from merged weights. FUSE avoids the extra disk file, **not** all memory copies or page-cache use. Agree device-specific RAM and latency limits before promotion.
- **Release:** Exercise clean install, disconnected plug, reboot, service restart, model switch, refresh and revert on a strictly confined device. Release the new model on an edge channel first. Retain the known-good unsplit model selection for rollback. If the mount or inference gate fails, keep the split variant disabled rather than weakening confinement or allocating another model-sized file.
