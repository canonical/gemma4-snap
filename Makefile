SHELL := /bin/bash

# Always run `hf` via pipx to avoid relying on local `hf` installations.
hf := pipx run --spec "huggingface_hub[cli]" hf

SNAP_NAME ?= gemma4
ENGINE ?= cpu

.PHONY: all help init init-submodules install-deps download-models \
	download-model-e2b download-model-e2b-qat \
	download-model-e4b download-model-e4b-qat \
	download-model-12b download-model-12b-qat \
	download-model-26b-a4b download-model-26b-a4b-qat \
	download-model-e4b-ov download-model-12b-ov \
	download-model-e2b-mtp-draft download-model-e4b-mtp-draft \
	download-model-12b-mtp-draft download-model-26b-a4b-mtp-draft \
	build install upload smoke-test

all: help

#
# Main targets
#

help: ## Show this help message
	@echo "Usage: make <target>"
	@echo
	@echo "Targets:"
	@# List all targets with descriptions (lines starting with '##'):
	@grep -E '^[a-zA-Z0-9_-]+:.*## .*$$' $(MAKEFILE_LIST) | \
		sort | \
		awk 'BEGIN {FS = ":.*## "}; {printf "  %-11s %s\n", $$1, $$2}'

init: init-submodules install-deps download-models ## Initialize the build environment (dependencies, model weights, submodules, etc.)

build: ## Build the snap
	./dev/build.sh

install: ## Install the snap
	./dev/install.sh

upload: ## Upload the snap
	./dev/upload.sh

smoke-test: ## Run smoke tests (override with SNAP_NAME=... ENGINE=...)
	sudo ./dev/smoke-test.sh $(SNAP_NAME) $(ENGINE)

#
# Supporting targets
#

install-deps:
	@echo "Installing dependencies..."
	@# Ensure pipx is available for running the hf CLI.
	@command -v pipx >/dev/null 2>&1 || { \
		sudo apt-get update; \
		sudo apt-get install -y pipx; \
	}

init-submodules:
	@echo "Initializing submodules..."
	@if git submodule status | grep -q '^-'; then \
		git submodule update --init; \
	fi

download-models: download-model-e2b download-model-e2b-qat download-model-e2b-mtp-draft \
    download-model-e4b download-model-e4b-qat download-model-e4b-mtp-draft \
    download-model-12b download-model-12b-qat download-model-12b-mtp-draft \
    download-model-26b-a4b download-model-26b-a4b-qat download-model-26b-a4b-mtp-draft \
    download-model-e4b-ov download-model-12b-ov

# OVMS 2026.4.1's minja parser rejects implicit string concatenation in the
# 12B chat template. Join the literals so OVMS can load the chat endpoint.
download-model-12b-ov: private MODEL_DIR := components/model-12b-int4-ov
download-model-12b-ov:
	set -e; \
	if [[ $$(uname -m) == x86_64 ]]; then \
		$(hf) download OpenVINO/gemma-4-12B-it-int4-ov \
			--revision 9351aefa5cef72b1405b224264a87d98588d4e15 \
			--exclude .gitattributes --local-dir "$(MODEL_DIR)"; \
		cd "$(MODEL_DIR)"; \
		printf '%s\n' '7a0af416fb375f25aa9e4d5a4d4240c5e07a0b8c572ae4b096e463607c9a54c6  openvino_language_model.bin' | sha256sum --check; \
		sed -z -i 's/"\n \+"//g' chat_template.jinja; \
		split --number=2 --numeric-suffixes=1 --suffix-length=5 --additional-suffix=-of-00002.bin \
			openvino_language_model.bin openvino_language_model-; \
		rm -- openvino_language_model.bin; \
	fi

download-model-e2b:
	@echo "Downloading Gemma 4 E2B model weights..."
	$(hf) download unsloth/gemma-4-E2B-it-GGUF gemma-4-E2B-it-Q4_K_M.gguf \
		--local-dir components/model-e2b-q4-k-m-gguf/
	$(hf) download unsloth/gemma-4-E2B-it-GGUF mmproj-BF16.gguf \
		--local-dir components/mmproj-e2b-bf16-gguf/

download-model-e2b-qat:
	@echo "Downloading Gemma 4 E2B QAT model weights..."
	$(hf) download unsloth/gemma-4-E2B-it-qat-GGUF gemma-4-E2B-it-qat-UD-Q4_K_XL.gguf \
		--local-dir components/model-e2b-qat-q4-k-xl-gguf/
	$(hf) download unsloth/gemma-4-E2B-it-qat-GGUF mmproj-BF16.gguf \
		--local-dir components/mmproj-e2b-qat-bf16-gguf/

download-model-e4b:
	@echo "Downloading Gemma 4 E4B model weights..."
	$(hf) download unsloth/gemma-4-E4B-it-GGUF gemma-4-E4B-it-Q4_K_M.gguf \
		--local-dir components/model-e4b-q4-k-m-gguf/
	$(hf) download unsloth/gemma-4-E4B-it-GGUF mmproj-BF16.gguf \
		--local-dir components/mmproj-e4b-bf16-gguf/

download-model-e4b-qat:
	@echo "Downloading Gemma 4 E4B QAT model weights..."
	$(hf) download unsloth/gemma-4-E4B-it-qat-GGUF gemma-4-E4B-it-qat-UD-Q4_K_XL.gguf \
		--local-dir components/model-e4b-qat-q4-k-xl-gguf/
	$(hf) download unsloth/gemma-4-E4B-it-qat-GGUF mmproj-BF16.gguf \
		--local-dir components/mmproj-e4b-qat-bf16-gguf/

download-model-12b:
	@echo "Downloading Gemma 4 12B model weights..."
	$(hf) download inference-snaps/gemma-4-12B-it-Q4_K_M-5GB \
		--local-dir components/model-12b-q4-k-m-gguf
	$(hf) download unsloth/gemma-4-12b-it-GGUF mmproj-BF16.gguf \
		--local-dir components/mmproj-12b-bf16-gguf/

download-model-12b-qat:
	@echo "Downloading Gemma 4 12B QAT model weights..."
	$(hf) download inference-snaps/gemma-4-12B-it-qat-UD-Q4_K_XL-5GB \
		--local-dir components/model-12b-qat-q4-k-xl-gguf
	$(hf) download unsloth/gemma-4-12B-it-qat-GGUF mmproj-BF16.gguf \
		--local-dir components/mmproj-12b-qat-bf16-gguf/

download-model-26b-a4b:
	@echo "Downloading Gemma 4 26B A4B model weights..."
	$(hf) download inference-snaps/gemma-4-26B-A4B-it-UD-Q4_K_M-5GB \
		--local-dir components/model-26b-a4b-q4-k-m-gguf
	$(hf) download unsloth/gemma-4-26B-A4B-it-GGUF mmproj-BF16.gguf \
		--local-dir components/mmproj-26b-bf16-gguf/

download-model-26b-a4b-qat:
	@echo "Downloading Gemma 4 26B A4B QAT model weights..."
	$(hf) download inference-snaps/gemma-4-26B-A4B-it-qat-UD-Q4_K_XL-5GB \
		--local-dir components/model-26b-a4b-qat-q4-k-xl-gguf
	$(hf) download unsloth/gemma-4-26B-A4B-it-qat-GGUF mmproj-BF16.gguf \
		--local-dir components/mmproj-26b-qat-bf16-gguf/

download-model-e4b-ov:
	@echo "Downloading Gemma 4 E4B OpenVINO model weights..."
	$(hf) download OpenVINO/gemma-4-E4B-it-int4-ov \
		--revision d3fd04ed23409c6f411ca6e6276be494f77836e1 \
		--local-dir components/model-e4b-it-int4-ov/gemma4-e4b-it-int4-ov
	@echo "OVMS writes graph.pbtxt at runtime; pointing it to /tmp because component files are read-only..."
	ln -sf /tmp/graph.pbtxt ./components/model-e4b-it-int4-ov/gemma4-e4b-it-int4-ov/graph.pbtxt

download-model-e2b-mtp-draft:
	@echo "Downloading Gemma 4 E2B MTP draft model weights..."
	$(hf) download unsloth/gemma-4-E2B-it-qat-GGUF mtp-gemma-4-E2B-it.gguf \
		--local-dir components/mtp-e2b-gguf/

download-model-e4b-mtp-draft:
	@echo "Downloading Gemma 4 E4B MTP draft model weights..."
	$(hf) download unsloth/gemma-4-E4B-it-qat-GGUF mtp-gemma-4-E4B-it.gguf \
		--local-dir components/mtp-e4b-gguf/

download-model-12b-mtp-draft:
	@echo "Downloading Gemma 4 12B MTP draft model weights..."
	$(hf) download unsloth/gemma-4-12B-it-qat-GGUF mtp-gemma-4-12B-it.gguf \
		--local-dir components/mtp-12b-gguf/

download-model-26b-a4b-mtp-draft:
	@echo "Downloading Gemma 4 26B A4B MTP draft model weights..."
	$(hf) download unsloth/gemma-4-26B-A4B-it-qat-GGUF mtp-gemma-4-26B-A4B-it.gguf \
		--local-dir components/mtp-26b-a4b-gguf/
