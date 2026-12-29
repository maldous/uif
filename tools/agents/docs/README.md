# Local documentation checks

Run from the UIF checkout with Python 3.12 and Git.

```sh
bash tools/agents/docs/check.sh .
python3 -B -m unittest discover -s tools/agents/docs
```

The first command verifies the role, repository, policy digest, guide paths,
decision records and rendered index. It also checks local documentation links
and Markdown fragments offline. Stage new paths before running it so they are
visible to the Git-backed index. See the
[instruction index standard](../../../docs/agents/documentation-standard.md).

For a bounded search of the catalogued source at the current committed revision,
run `python3 -B tools/agents/docs/search.py . "environment-owned"`. It returns the
root instructions first and then matching guides with their source hashes.
Check applicable nested instructions before acting. Keep results within the
repository audience.
