#!/bin/bash

set -euo pipefail

modelctl diagnose --serve-fallback=openai

engine="$(modelctl engine --format=json | jq -er .name)"
if [[ "$engine" == intel-cpu || "$engine" == intel-gpu ]]; then
    model="$(modelctl model --format=json)"
    id="$(jq -er .name <<<"$model")"
    if [[ -f "$SNAP/split-models/$id.json" ]]; then
        # modelctl run normally waits up to an hour for absent components.
        for component in openvino-model-server $(jq -er '.components[]' <<<"$model"); do
            if [[ ! -d "$SNAP_COMPONENTS/$component" ]]; then
                echo "$id revision $SNAP_REVISION: missing component; install $SNAP_INSTANCE_NAME+$component" >&2
                exit 1
            fi
        done
    fi
fi
exec modelctl run --share-provider -- "$SNAP/engines/$engine/server" "$@"
