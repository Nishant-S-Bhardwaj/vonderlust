# Terraform conventions

- For each new Terraform resource, expose its useful identifiers, endpoints, or ARNs through the appropriate module and root `outputs.tf` files. Do not output secrets or redundant internal details.
- Put environment-specific and configurable values in typed, documented variables and reference those variables from resources. Keep only fixed protocol/API values and other true invariants inline.
