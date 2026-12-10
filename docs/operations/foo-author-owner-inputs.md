# Foo Author owner inputs

`build_foo_author_attempt_inputs` supplies the two real Native attempt readers
expected by the protected outer site. Its Control reader reopens the
root-published admission leaf against the independently pinned writable
policy. Its workspace reader reopens the exact Native workspace original
against that same policy and rechecks the admission before returning. It
does not turn standing no-write approval into a writable decision.

Binding is inert. The later existing Native admission boundary independently
checks the current grant, assignment, process identity and workspace placement.
There is no privileged writer in the Native read-only return value.

## Required owner inputs

Keep the already accepted `bind_foo_writable_site_policy` sequence: the enrolled
Control owner provisions the independently reviewed plan, Native prepares or
reopens that exact workspace, and the authorized installer publishes the
immutable admission only from authenticated post-grant Control and Native
readback. Keep those original identities and paths. A missing or changed
original is unresolved, not permission to generate another attempt.

The sender owner separately supplies protected Python source exporting the
synchronous function:

```python
def build_enrolled_author_senders(*, composition, orchestration, publication):
    # Return the owner's actual typed ports from its existing enrollment.
    return {"senders": enrolled_sender_ports}
```

The return value is a tuple of `FooAuthorSenderPorts`, optionally with the
existing Responses `prepared_author` reservation. Construct each port through
the existing stock, OpenRouter or hosted Author site. Do not reuse an Assess
or Review enrollment, infer an account/credential epoch from a catalogue,
or substitute an assignment publisher for a model sender. Merely rendering
or hashing this source does not commission a sender.

## Source assembly

After selecting actual owner inputs, render the attempt factory without
executing the sender source:

```bash
python3 -B tools/delivery/render_foo_author_owner.py \
  --sender-owner "$sender_owner" --sender-owner-sha256 "$sender_owner_sha" \
  --policy-path "$author_policy" --policy-sha256 "$author_policy_sha" \
  --installation-sha256 "$installation_sha" \
  --admission-root "$author_admission_root" --workspace-root "$native_uif_root" \
  --journal-root "$native_workspace_journal" --source-records "$native_source_records"
```

The existing owner renders `render_foo_author_enrollment` from its actual
sender ports for the selected installation/release, independently reviews and
pins those bytes, then feeds that manifest and this generated owner source to
`render_foo_author_site.py`. Use `render_foo_author_overlay.py --arm-existing`
only with the independently selected final site and bridge hashes. The
combined release owner preserves source and closure pins, existing project
pauses and original recovery records. Rendering creates no live activation.

Installation, controlled admission and useful execution require the existing
supported release/owner path and its independent terminal readback. A socket
node, running private App Server, manifest or matched site hash proves no
current writable grant, allowance or successful delivery.
