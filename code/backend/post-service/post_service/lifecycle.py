"""Post state changes shared by the HTTP API and the event consumer."""
import logging

from vonderlust_common import events

log = logging.getLogger(__name__)


def publish_best_effort(publisher, event_type, data):
    if publisher is None:
        return
    try:
        publisher.publish(event_type, data)
    except Exception:  # noqa: BLE001 - nothing consumes post.* yet; never fail the request for it
        log.exception("could not publish %s", event_type)


def after_status_change(cache, publisher, post_id, new_status):
    if new_status is None:
        return
    log.info("post %s is now %s", post_id, new_status)
    cache.delete(f"post:{post_id}")
    if new_status == "published":
        cache.bump("feed")
        publish_best_effort(publisher, events.POST_PUBLISHED, {"postId": post_id})


def handle_media_event(repo, cache, publisher, event):
    """media.ready / media.rejected -> update read model, then publish or fail posts."""
    data = event.get("data") or {}
    media_id = data.get("mediaId")
    if not media_id:
        log.warning("ignoring %s without mediaId", event.get("type"))
        return
    status = "ready" if event.get("type") == events.MEDIA_READY else "rejected"
    for post_id in repo.apply_media_event(media_id, status, data.get("kind")):
        after_status_change(cache, publisher, post_id, repo.recompute_status(post_id))
