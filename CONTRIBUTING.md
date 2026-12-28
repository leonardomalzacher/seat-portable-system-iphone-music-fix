# Contributing

**Results from other units help most**, good or bad. Open an issue with:

- the output of `python tools/check_unit.py`
- car, model year, phone model and iOS version
- what happened: how many of about ten connections played music, before and after the fix
- optional: the output of `python tools/a2dp_timeline.py` ([docs/logging.md](docs/logging.md))

**Never post:** raw logs, `version.xml` (contains your VIN), anything from `NAVIGON\Dat` (GPS history), phone names,
Bluetooth addresses, or Garmin files such as `PhoneApplication.exe`.

**A profile for another version:** follow [docs/porting.md](docs/porting.md) and send the `profiles/*.json` file as a pull
request. It stays `"status": "untested"` until the issue or pull request describes a test on a real unit: at least ten
connections and one call, without restarts. Then change it to `"field-tested"`, add `"sha256_patched"`, and
`check_unit.py` will report that version as supported. `fix.ps1` still needs `-Port` for it.

**The check says `NOT_SUPPORTED`:** post its output. If you can, add what `tools/find_sites.py` prints and what you found with
"If a check fails" in the porting guide.

**Licence:** [MIT](LICENSE). By contributing you agree to that for your part.

**Code changes:** run the tests in [docs/verify.md](docs/verify.md). Keep the tools free of extra dependencies.
