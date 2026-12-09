"""In-process author relay candidate. No server, account or provider enrollment."""

import os
from threading import Lock

from .native_model_adapter import UnconfirmedTurn
from .stokowski_openrouter_author_receipts import (
    AuthorGenerationJournal, post_author_request, reconcile_author_requests,
)
from .stokowski_ordinary_openrouter_worker import verified_ordinary_generation
from .stokowski_openrouter_author_sse import negotiate_streaming_request, render_completion_sse


class AuthorRelay:
    """One relay process per original; restart can reconcile but cannot dispatch/adopt."""

    def __init__(self, journal, *, key, lookup, post=post_author_request,
                 reconcile=reconcile_author_requests):
        if type(journal) is not AuthorGenerationJournal:
            raise ValueError("Expected an enrolled author journal")
        self._journal, self._key = journal, key
        self._lookup, self._post, self._reconcile = lookup, post, reconcile
        self._lock = Lock()
        self._forwarded = []
        self._held = True
        self._sealed = False
        # Never remove this entry, including on unwind: only one session can send.
        marker = journal.journal.with_suffix(".relay-owner")
        with journal._locked():
            if journal.journal.exists():
                raise UnconfirmedTurn("Prior author original requires read-only reconciliation")
            try:
                fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            except FileExistsError:
                raise UnconfirmedTurn("Prior author relay requires read-only reconciliation") from None
            try:
                os.fsync(fd)
                directory = os.open(journal.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            finally:
                os.close(fd)
        self._held = False

    def completion(self, body, *, purpose):
        """Verify the exact current generation before exposing any output bytes."""
        request, include_usage = negotiate_streaming_request(body)
        with self._lock:
            if self._held or self._sealed:
                raise UnconfirmedTurn("Author relay is no longer accepting requests")
            # Any failure after submission holds this session even if billing can be read back.
            self._held = True
            try:
                response = self._post(self._journal, request, purpose=purpose, key=self._key)
                generation_id = response["id"]
                if any(item[1] == generation_id for item in self._forwarded):
                    raise ValueError("Generation repeated")
                readback = self._lookup(generation_id, self._key)
                if not verified_ordinary_generation(self._journal.offer, response, readback):
                    raise ValueError("Generation proof differs")
                payload = render_completion_sse(
                    response, expected_model=self._journal.offer.model,
                    expected_generation=generation_id, include_usage=include_usage,
                )
            except (OSError, ValueError, TypeError, KeyError):
                raise UnconfirmedTurn("Original author output could not be verified") from None
            self._forwarded.append((purpose, generation_id))
            self._held = False
            return payload

    def finalize(self, *, client_completed):
        """Gate adoption after client success; only this session can attest output."""
        with self._lock:
            if self._held or self._sealed or client_completed is not True:
                self._held = True
                raise UnconfirmedTurn("Author relay output is held, incomplete or already sealed")
            self._sealed = True
            verified = self._reconcile(self._journal, self._key)
            if self._journal.verified_receipt() != verified or [
                (row["purpose"], row["generation"]) for row in verified["requests"]
            ] != self._forwarded:
                raise UnconfirmedTurn("Final receipts differ from the forwarded outputs")
            return verified
