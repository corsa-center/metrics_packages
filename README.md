# metrics_packages
Contains the packages for which metrics are being collected

## Adding a package

Use the dashboard's [Add a Package](https://corsa-center.github.io/dashboard/about/add-package/) form. It opens an "Add a package" issue here with the package file filled in, and the "Add package from issue" workflow checks the file and opens a pull request for a maintainer to review. If the check finds problems, the workflow comments on the issue; editing the issue checks it again. Once the pull request is open, edits to the issue no longer change it, so what a maintainer reviews is what gets merged: to change the file then, comment on the pull request. A new file from an issue may only use keys the metrics collector reads (the schema below, plus `collectors`), and no package file may use YAML anchors or aliases. You can also open the issue yourself and write the file by hand, using the schema below.

## Adding a package

Use the dashboard's [Add a Package](https://corsa-center.github.io/dashboard/about/add-package/) form, or add a `package_config/<owner>_<repo>.yaml` file by hand, and open a pull request. The [Check package config](.github/workflows/check-package-config.yml) workflow checks the file against the schema below, makes sure the name and repository aren't already listed, and checks that the repository exists and is public. To run the same checks locally:

```
git clone https://github.com/corsa-center/metrics .metrics
python3 .metrics/tools/check_package_config.py --online package_config/<owner>_<repo>.yaml
```

The checker lives in the [metrics](https://github.com/corsa-center/metrics) repository, beside the code that reads these keys, so the two can't drift apart; this repository's workflows check it out from there. A new key is added there, in `tools/check_package_config.py` and `docs/PACKAGE_CONFIG.md`.

## Changing a preview password

An unpublished package's metrics are encrypted to its `preview_key`, so only someone with the preview password can read them; without a `preview_key` they aren't shown at all. To set a new password, use the "Change preview password" form at the bottom of the dashboard's [Add a Package](https://corsa-center.github.io/dashboard/about/add-package/) page. It opens a "Change preview password" issue here, and the "Change preview password from issue" workflow opens a pull request that replaces only the package file's `preview_key`, and mentions whoever added the package. A maintainer merges it once that person, or someone else who looks after the package, agrees. The new password works after the package's metrics are next collected.

## Schema

```
schema: 1
published: true|false # optional, default true; when false, the package is hidden from the catalog by default and its metrics are only shown to someone with the package's preview password
preview_key: # optional, only used when published is false; written by the dashboard's form from the preview password, which isn't stored anywhere
  x25519: string # public key, base64url
  salt: string # base64url
  iterations: integer
name: string # required, displayed on dashboard
description: string # optional, if provided will override repository description
repo_type: github|gitlab # required
repo_url: string # required
default_branch: string # optional
repo_branch: string # optional, the branch the CI/CD check reads runs for, instead of the default branch
cdash: string # optional, url of cdash dashboard if available
documentation: string # optional, defaults to repo_url
homepage: string # optional
primary_language: string # optional, overrides repository metadata
doi: string # optional, the software's own DOI (its Zenodo record, say), bare (10.xxxx/...) or as a https://doi.org/ URL
dois: # optional, papers to credit the software with when they aren't declared in the repository (CITATION.cff); formal citations count the works citing any of them; at most 10
  - string
spack_repo: string # optional, git URL of the Spack package repository holding this package's recipe, when it is not in Spack's builtin repository (a list is also accepted)
spack_package: string # optional, the Spack package to use when several recipes build from the repository
pypi_package: string # optional, the project's PyPI package, when it is built from somewhere else and doesn't link back to the repository
related_repositories: # optional, companion repositories (owner/repo) whose contributors count with this one's in Contributor Abandonment Forecasting
  - string
mention_names: # optional, what papers call the software when that isn't `name`; Informal Mentions counts papers using any of these instead
  - string
mention_context: # optional, terms a paper must also contain to count as an Informal Mention, for a name that is also a common word
  - string
indicators: # optional, the project's own indicators, shown as "reported by the project" rows of a section and never scored
  - section: string # required, a metric path, such as quality/performance
    label: string # required
    value: string # required
    url: string # optional, an http(s) link to the source

# Per-metric overrides for sub-metrics that are N/A or have known fixed values.
# Keys are the exact sub-metric labels from the CASS Sustainability Metrics Report v3.
# Supported values: "N/A", or any descriptive string.
overrides:
  metric:
    sub-metric: "N/A" | string
```
