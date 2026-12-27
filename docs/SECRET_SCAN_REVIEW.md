# Secret scan findings — reviewed false positives

The full-history Gitleaks scan identified seven matches for the generic-api-key rule in historical versions of `scripts/production_cycle.py`.

Manual review of each redacted match at its exact commit and line confirms that every match is a variable named `match_cache_key`, `standings_key`, or `check_key`. These values are cache resource identifiers such as `matches:COMPETITION:DATE:DATE` and `daily-odds-check:COMPETITION`; they are not credentials, tokens, API keys, passwords, or connection strings.

The seven exact Gitleaks fingerprints are allowlisted in `.gitleaksignore` to suppress only these reviewed historical false positives. Do not broaden this allowlist to entire files or rules. New fingerprints must be reviewed individually before any suppression.

The scan report was redacted. No secret values were copied into this document or the repository. This finding does not prove that a token was never exposed outside the scanned Git refs or through external logs, forks, caches, or deployments; rotate any credential independently known to have been exposed.
