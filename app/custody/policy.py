"""The one published stop cutoff for the whole studio.

The task permits fixing the cutoff at either ``both_protected`` (the moment the
two bench protection first-actions are effective) or ``first_join`` (the
acceptance service's first formal sign-commit).  Exactly one value is
published through ``GET /join-custody`` and used by every state machine.

The stop/join logic in :mod:`app.joins.custody` keeps both branches so the
shipped scenario checker can be exercised under either published caliber;
the value below is the studio's fixed choice.
"""

COMMIT_AT = 'first_join'
