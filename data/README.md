# Data snapshots

CSV snapshots are exports of records collected by this project from the National Grid ESO Carbon Intensity API. They preserve outcomes, poll metadata and model-fit manifests so a reviewer can inspect the provenance and analysis inputs. They are not a third-party ready-made dataset.

Exports intentionally omit raw quarantine bodies, credentials, and local scheduler logs. Poll hashes link each API response to its outcome records. The live application still requires Oracle Database Free and a local `.env`; no credential is included.

Attribution: Contains National Grid ESO Carbon Intensity data, licensed under CC BY 4.0.
