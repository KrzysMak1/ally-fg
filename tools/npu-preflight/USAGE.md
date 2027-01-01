# Linux XDNA inventory

Run as the gaming user with Python 3.9+ from the repository root.

```sh
python3 tools/npu-preflight/preflight.py
python3 tools/npu-preflight/preflight.py --lib-dir /path/to/ort/lib --models /path/to/local/contexts
python3 -B tools/npu-preflight/test_preflight.py
```

[AMD Ryzen AI Linux instructions](https://ryzenai.docs.amd.com/en/latest/linux.html)
for 1.9 list Ubuntu 24.04 LTS and kernel 6.10 or later, with consumer
support beginning at Strix Point. Check the release-specific device list.
A PCI match alone cannot establish support. The [driver](https://github.com/amd/xdna-driver)
and matching XRT packages are separate components.

* No candidates? Check BIOS NPU enablement and PCI visibility. An empty
  inventory can also reflect a restricted container or an unknown PCI ID.
* Check amdxdna binding on the same PCI function as the accelerator.
  Inspect kernel logs for firmware errors if binding fails. Check the
  reported node's ACL if denied. Access checks cannot prove open or ioctl success.
* Inspect search_dirs and repeat --lib-dir for nonstandard paths, including
  wheel library directories. Search uses readable filenames only, without
  evaluating loader caches, ELF validity, dependencies or ABI compatibility.
  For a separate driver/runtime check AMD recommends xrt-smi examine.
* src/ort_npu.rs registers VitisAIExecutionProvider, selects an EP device
  and creates three Windows v4 sessions. With --models compare each size and
  SHA-256 against a trusted release record. Record source, compiler, target
  and runtime versions independently. The inventory cannot authenticate
  provenance, parse ONNX or establish Linux portability of cached contexts.

Exit 1 lists missing evidence. Exit 0 requires a bound, permission-accessible
node, four library candidates and, if requested, three nonempty files.
Neither result proves inference. That requires an independently validated
Linux session with CPU fallback disabled and verified NPU execution.
