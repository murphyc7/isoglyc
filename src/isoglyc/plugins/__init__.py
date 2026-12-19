"""Generic plugin infrastructure: registries and entry-point discovery (ADR-0003).

Standard library only. The Protocols for each plugin kind live beside the code that uses
them (for example ``isoglyc.ingest.protocol``), so this package never imports the data model.
"""
