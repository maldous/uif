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

## Use the launcher

Use the launcher in the reviewed UIF checkout. It loads the checker, catalogue,
search code and policy from that same checkout. Pass the UIF checkout or a
different repository with a catalogue for the same policy version.

```sh
tools/agents/docs/uif-docs . check
tools/agents/docs/uif-docs . export
tools/agents/docs/uif-docs . brief
tools/agents/docs/uif-docs . search "environment-owned"
```

Export, brief and search require a clean target checkout. Keep their output
within that repository's authorized audience. An older launcher in
`docs-tools-1396` can still select policy 2.0.1. During adoption, the maintainer
can point the existing command at the executable in a reviewed UIF checkout
and verify all four modes against a clean checkout with a matching catalogue.

The launcher handles a Foo shell that exports a Git configuration count
after removing every key. Named Git settings keep their normal precedence.
Git reports incomplete named settings. The target catalogue must match the
policy in the reviewed UIF checkout, including after a policy upgrade.
