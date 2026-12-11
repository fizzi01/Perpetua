.PHONY: help install install-dev install-build install-test clean clean-all build build-gui build-daemon build-release build-debug test lint lint-check gui-check pre-commit-check hooks-install hooks-config-venv format check run deps-update deps-show

# Variables
PYTHON := python3
POETRY := poetry
PROJECT_NAME := Perpetua
BUILD_DIR := .build
GUI_DIR := src-gui
SRC_DIR := src
PYTHON_VENV ?= $(shell git config --get perpetua.pythonVenv 2>/dev/null)
VENV_BIN := $(if $(PYTHON_VENV),$(PYTHON_VENV)/bin/,)
ARGS :=

# Colors for output
BLUE := \033[0;34m
GREEN := \033[0;32m
YELLOW := \033[0;33m
RED := \033[0;31m
NC := \033[0m # No Color


# Default target
help: ## Show this help message
	@echo "$(BLUE)$(PROJECT_NAME) - Makefile Commands$(NC)"
	@echo ""
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  $(GREEN)%-20s$(NC) %s\n", $$1, $$2}'
	@echo ""


lock:  ## Generate or update poetry.lock
	$(POETRY) lock

## Installation targets
install: lock ## Install runtime dependencies only
	@echo "$(BLUE)Installing runtime dependencies...$(NC)"
	$(POETRY) install --only main
	@echo "$(GREEN)Runtime dependencies installed$(NC)"

install-dev: lock ## Install dev dependencies
	@echo "$(BLUE)Installing dev dependencies...$(NC)"
	$(POETRY) install --only dev
	@echo "$(GREEN)Dev dependencies installed$(NC)"

install-build: lock ## Install runtime and build dependencies
	@echo "$(BLUE)Installing runtime and build dependencies...$(NC)"
	$(POETRY) install --only main,build
	@echo "$(GREEN)Build dependencies installed$(NC)"

install-test: lock ## Install runtime and test dependencies
	@echo "$(BLUE)Installing runtime and test dependencies...$(NC)"
	$(POETRY) install --only main,test
	@echo "$(GREEN)Test dependencies installed$(NC)"

## Build targets
build: install-build ## Build both GUI and daemon (release mode). Use ARGS="..." for extra arguments
	@echo "$(BLUE)Building $(PROJECT_NAME)...$(NC)"
	$(POETRY) run build $(ARGS)
	@echo "$(GREEN)Build completed$(NC)"

build-gui: install-build ## Build GUI only. Use ARGS="..." for extra arguments
	@echo "$(BLUE)Building GUI...$(NC)"
	$(POETRY) run build --skip-daemon $(ARGS)
	@echo "$(GREEN)GUI build completed$(NC)"

build-daemon: install-build ## Build daemon only. Use ARGS="..." for extra arguments
	@echo "$(BLUE)Building daemon...$(NC)"
	$(POETRY) run build --skip-gui $(ARGS)
	@echo "$(GREEN)Daemon build completed$(NC)"

build-release: install-build ## Build in release mode with clean. Use ARGS="..." for extra arguments
	@echo "$(BLUE)Building $(PROJECT_NAME) (release mode)...$(NC)"
	$(POETRY) run build --clean $(ARGS)
	@echo "$(GREEN)Release build completed$(NC)"

build-debug: install-build ## Build in debug mode. Use ARGS="..." for extra arguments
	@echo "$(BLUE)Building $(PROJECT_NAME) (debug mode)...$(NC)"
	$(POETRY) run build --debug $(ARGS)
	@echo "$(GREEN)Debug build completed$(NC)"

## Clean targets
clean: ## Clean build artifacts
	@echo "$(BLUE)Cleaning build artifacts...$(NC)"
	rm -rf $(BUILD_DIR)
	rm -rf $(GUI_DIR)/dist
	rm -rf $(SRC_DIR)/__pycache__
	rm -rf $(SRC_DIR)/.ruff_cache
	@echo "$(GREEN)Build artifacts cleaned$(NC)"

clean-all: clean ## Clean all artifacts including Poetry cache and node_modules
	@echo "$(BLUE)Cleaning all artifacts...$(NC)"
	rm -rf $(GUI_DIR)/src-tauri/target
	rm -rf $(GUI_DIR)/node_modules
	$(POETRY) cache clear pypi --all -n 2>/dev/null || true
	@echo "$(GREEN)All artifacts cleaned$(NC)"

## Development targets
test: install-test ## Run tests
	@echo "$(BLUE)Running tests...$(NC)"
	$(POETRY) run pytest
	@echo "$(GREEN)Tests completed$(NC)"

test-verbose: install-test ## Run tests with verbose output
	@echo "$(BLUE)Running tests (verbose)...$(NC)"
	$(POETRY) run pytest -v
	@echo "$(GREEN)Tests completed$(NC)"

lint: install-dev ## Run linter (ruff)
	@echo "$(BLUE)Running linter...$(NC)"
	$(POETRY) run ruff check $(SRC_DIR)
	@echo "$(GREEN)Linting completed$(NC)"

lint-check: ## Run Python lint checks without installing dependencies
	@echo "$(BLUE)Running Python checks...$(NC)"
	@if [ -n "$(PYTHON_VENV)" ] && [ -x "$(VENV_BIN)ruff" ]; then \
		"$(VENV_BIN)ruff" check $(SRC_DIR); \
	elif $(POETRY) run ruff --version >/dev/null 2>&1; then \
		$(POETRY) run ruff check $(SRC_DIR); \
	elif command -v ruff >/dev/null 2>&1; then \
		ruff check $(SRC_DIR); \
	else \
		echo "$(RED)ruff is not installed. Set PYTHON_VENV=/path/to/venv or run 'make install-dev'.$(NC)"; \
		exit 127; \
	fi
	@echo "$(GREEN)Python checks completed$(NC)"

lint-fix: install-dev ## Run linter and fix issues
	@echo "$(BLUE)"Running linter and fixing issues..."$(NC)"
	$(POETRY) run ruff check --fix $(SRC_DIR)
	@echo "$(GREEN)Linting and fixing completed$(NC)"

format: install-dev ## Format code with ruff
	@echo "$(BLUE)Formatting code...$(NC)"
	$(POETRY) run ruff format $(SRC_DIR)
	$(POETRY) run ruff check --fix $(SRC_DIR)
	@echo "$(GREEN)Code formatted$(NC)"

check: lint gui-check test ## Run linter, GUI checks, and tests
	@echo "$(GREEN)All checks passed$(NC)"


## GUI specific targets
gui-install: ## Install GUI dependencies (npm)
	@echo "$(BLUE)Installing GUI dependencies...$(NC)"
	cd $(GUI_DIR) && npm install
	@echo "$(GREEN)GUI dependencies installed$(NC)"

gui-check: ## Run GUI type checks
	@echo "$(BLUE)Running GUI checks...$(NC)"
	cd $(GUI_DIR) && npm run typecheck
	@echo "$(GREEN)GUI checks completed$(NC)"

pre-commit-check: lint-check gui-check ## Run checks used by the git pre-commit hook
	@echo "$(GREEN)Pre-commit checks passed$(NC)"

hooks-install: ## Enable repository git hooks
	@git config core.hooksPath .githooks
	@echo "$(GREEN)Git hooks enabled$(NC)"

hooks-config-venv: ## Configure a local Python venv for git hooks. Use VENV=.venv
	@if [ -z "$(VENV)" ]; then \
		echo "$(RED)Usage: make hooks-config-venv VENV=/path/to/venv$(NC)"; \
		exit 2; \
	fi
	@git config perpetua.pythonVenv "$(VENV)"
	@echo "$(GREEN)Git hooks Python venv set to $(VENV)$(NC)"

gui-dev: ## Run GUI in development mode
	@echo "$(BLUE)Starting GUI development server...$(NC)"
	cd $(GUI_DIR) && npm run tauri dev
	@echo "$(GREEN)GUI development server stopped$(NC)"

## Info targets
info: ## Show project information
	@echo "$(BLUE)Project Information:$(NC)"
	@echo "  Name:    $(PROJECT_NAME)"
	@echo "  Python:  $$($(POETRY) --version)"
	@echo "  Poetry:  $$($(POETRY) --version)"
	@echo "  Build:   $(BUILD_DIR)"
	@echo ""
	@echo "$(BLUE)Directories:$(NC)"
	@ls -lh | grep "^d" || true

version: ## Show version
	@echo "$(BLUE)$(PROJECT_NAME) Version:$(NC)"
	@grep '^version' pyproject.toml | head -1 | cut -d'"' -f2
