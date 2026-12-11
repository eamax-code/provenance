#!/usr/bin/env python
"""Revoke an API key by its id (P7): temporary keys (a load test, a drill) are revoked right
after use. The key itself is never needed or printed.

Usage: python scripts/revoke_api_key.py <key id>
"""

from __future__ import annotations

import argparse
import sys
import uuid

from _bootstrap import bootstrap

from app.db.models import ApiKey
from app.services.api_keys import revoke_key


def revoke(db, key_id) -> ApiKey | None:
    try:
        key_id = uuid.UUID(str(key_id))
    except ValueError:
        return None
    key = db.get(ApiKey, key_id)
    if key is not None:
        revoke_key(db, key, actor="script")
        db.commit()
    return key


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("key_id")
    args = parser.parse_args()
    _settings, Session = bootstrap()
    db = Session()
    try:
        key = revoke(db, args.key_id)
        if key is None:
            print(f"no key with id {args.key_id}", file=sys.stderr)
            return 1
        print(f"key_id={key.id} active={key.is_active} revoked_at={key.revoked_at}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
