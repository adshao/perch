# SPDX-License-Identifier: Apache-2.0
.DEFAULT_GOAL := help
.PHONY: help upstream tools check check-vault check-multivault check-lockvault image check-rattle check-tool check-lifter antt-check

help:
	@echo "Perch: prove what a smart contract does, from its EVM bytecode"
	@echo
	@echo "make tools         get AnTT and build it with its two proof kernels"
	@echo "make check         prove the vaults' bytecode and try to break the proofs"
	@echo "make image         build Rattle's compiler in Docker, which takes hours"
	@echo "make check-rattle  check the vaults' Rattle contracts, which needs that image"
	@echo "make check-tool    test the perch tool, its token and the general compiler, which needs that image too"
	@echo "make check-lifter  prove what the token's bytecode does, which needs that image too"
	@echo "make antt-check    test the changes to AnTT"

upstream:
	bash upstream/fetch.sh

tools: upstream
	cd antt && cargo build --release --locked -p antt -p antt-core

check: check-vault check-multivault check-lockvault

check-vault check-multivault check-lockvault: check-%:
	bash evm/check.sh $*

image:
	bash evm/export/image.sh

check-rattle:
	bash evm/export/run.sh vault
	bash evm/export/run.sh multivault
	bash evm/export/run.sh lockvault

check-tool:
	python3 evm/tool/bytes.py
	python3 evm/tool/refused.py
	bash evm/tool/check.sh
	python3 evm/tool/perch.py prove evm/token
	python3 evm/token/plant.py
	cd evm/token && forge test

check-lifter:
	bash evm/lifter/check.sh

antt-check:
	$(MAKE) -C antt release-check
