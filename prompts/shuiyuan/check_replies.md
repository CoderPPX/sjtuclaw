# Shuiyuan Reply Notifications Tool

This repository exposes `check_shuiyuan_replies` for polling replies to the
currently authenticated Shuiyuan user.

## Usage

Initial poll:

```json
{
  "after_notification_id": 0,
  "unread_only": true,
  "limit": 20
}
```

The result contains a `latest_notification_id`. Pass it back on the next poll:

```json
{
  "after_notification_id": 123456,
  "unread_only": true,
  "limit": 20
}
```

If `has_more` is `true`, immediately poll again with the returned cursor before
waiting for the next scheduled interval. To read a returned reply, call
`read_shuiyuan` with its `topic_id` and `post_numbers=[post_number]`.

## Characteristics

- Read-only: it never calls `PUT /notifications/mark-read.json` and does not
  change the read state in Shuiyuan.
- Polling, not push: the tool performs one notification check per invocation.
  Continuous monitoring requires an agent scheduled task or another caller to
  invoke it periodically.
- Cursor-based deduplication: `after_notification_id` prevents already observed
  notifications from being returned again.
- Reply-specific: it filters for Discourse's `replied` notification type and
  excludes mentions, likes, quotes, private messages, and other notifications.
- Site-compatible: it reads `notification_types.replied` from `/site.json`
  instead of hard-coding a numeric notification type.
- Bounded output: `limit` defaults to 20 and accepts 1 through 50. Results are
  returned oldest-first so the cursor can safely advance without skipping a
  batch when `has_more` is true.
- Authentication: it uses the existing Shuiyuan User API Key and represents the
  notifications of that authenticated account.

## Result fields

Each item in `replies` includes:

- `notification_id`, `created_at`, and `read`
- `username` and `display_username`
- `topic_title`
- `topic_id` and stable URL-tail `post_number`
- `url`, suitable for opening directly or handing to another agent

The top-level `latest_notification_id` is the cursor for the next call.

## Official Discourse API references

- Notifications API (`GET /notifications.json`):
  https://docs.discourse.org/#tag/Notifications/operation/getNotifications
- Site API and `notification_types` (`GET /site.json`):
  https://docs.discourse.org/#tag/Site/operation/getSite
- Discourse API documentation:
  https://docs.discourse.org/
