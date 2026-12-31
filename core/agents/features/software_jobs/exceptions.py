"""Stable business errors of software jobs."""

from core.common.domain.errors import Conflict, NotFound


class SoftwareBatchNotFound(NotFound):
    code = "not_found"
    default_message = "No such software batch."


class SoftwareJobNotFound(NotFound):
    code = "not_found"
    default_message = "No such software job."


class TooManyWaitingJobs(Conflict):
    code = "too_many_waiting_jobs"
    default_message = "You already have many jobs waiting. Wait until some have finished, or cancel them."


class NothingToRetry(Conflict):
    code = "nothing_to_retry"
    default_message = "Nothing here failed, or it was already asked for again."


__all__ = ["NothingToRetry", "SoftwareBatchNotFound", "SoftwareJobNotFound", "TooManyWaitingJobs"]
