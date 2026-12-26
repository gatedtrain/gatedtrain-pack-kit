"""gatedtrain-pack-kit: the generic, trust-free parts every gatedtrain scenario pack needs.

The kit holds no trust logic (sealed set, alpha ledger, gate decisions stay in `gatedtrain`) and no machine facts. Every
refusal takes its rule id from the calling pack.
"""

__version__ = "0.1.0"                            # the one place; pyproject reads it, a test checks the changelog
