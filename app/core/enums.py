from enum import Enum


class ContactStatus(str, Enum):
    PENDING = "pending"        # imported, waiting to be drafted
    DRAFTED = "drafted"        # email generated (dry run file or Gmail draft)
    SENDING = "sending"        # explicit send request is in progress
    SENT = "sent"              # you sent it (or the agent did, in send mode)
    REPLIED = "replied"
    FAILED = "failed"          # see contacts.error
    SKIPPED = "skipped"        # do-not-contact / manually skipped


class SendMode(str, Enum):
    DRY_RUN = "dry_run"                    # render + log to file only
    DRAFT_FOR_REVIEW = "draft_for_review"  # create a Gmail draft, you click send
    SEND = "send"                          # agent sends (only after review phase)


class EmailKind(str, Enum):
    ROLE_SPECIFIC = "role_specific"
    GENERAL_INTEREST = "general_interest"
    FOLLOW_UP = "follow_up"
