# Changelog

All notable changes are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- - CareLink importer: reads pump, daily automatic insulin and sensor sections, pairs boluses, and undoes hand-set clock changes ([#18](https://github.com/murphyc7/isoglyc/pull/18)).
- Clock resolver for devices that follow a time zone, and a generic CSV importer for CGM readings. Import options now carry importer-specific settings ([#17](https://github.com/murphyc7/isoglyc/pull/17)).
- Importer contract suite and a seeded synthetic CareLink-style export generator with ground truth ([#16](https://github.com/murphyc7/isoglyc/pull/16)).
- Importer protocol, source detection and a generic plugin registry with entry-point discovery ([#15](https://github.com/murphyc7/isoglyc/pull/15)).
- Update schema tables following examination of real HCL pump data, revised ADRs ([#14](https://github.com/murphyc7/isoglyc/pull/14)).
- Add core data model ([#10](https://github.com/murphyc7/isoglyc/pull/10)).
- Finalise ADRs 0001-0005, update docs ([#9](https://github.com/murphyc7/isoglyc/pull/9)).
- Updated development docs, PR template ([#6](https://github.com/murphyc7/isoglyc/pull/6)).

## [0.0.1]

### Added
- Repository foundation: packaging, CI, architecture contracts, governance files and ADRs 0001-0005.
- Glucose unit conversion (mg/dL and mmol/L) as the first tested module.
- Standing research-and-education disclaimer in CLI output.
