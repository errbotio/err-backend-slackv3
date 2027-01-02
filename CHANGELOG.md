# Changelog
All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](http://keepachangelog.com/en/1.0.0/)
and this project adheres to [Semantic Versioning](http://semver.org/spec/v2.0.0.html).

## [0.4.0] Unreleased
### Added
 - Add `.pre-commit-config.yaml`, packaging/entry-point discovery tests, and testing/development instructions in `README.md` (#117) (@sijis).
 - Document Slack bookmarks API usage via `self._bot.slack_web` in `docs/developers.rst` (#51, #125) (@sijis).
 - Expose `msg.extras["is_edit"]` for edited Slack messages (`message_changed`) and document usage in `docs/developers.rst` (#36, #126) (@sijis).
 - Support experimental `in_reply_to` threaded file uploads in `send_stream_request()` and document usage in `docs/developers.rst` (#127) (@sijis).
### Changed
 - Format source and test files with `ruff`/`isort`, add Ruff configuration to `pyproject.toml`, and update CI/tox Python versions (#116) (@sijis).
 - Update runtime/dev dependencies, test Python 3.12–3.14 in CI/tox, and configure Ruff lint rules (#117) (@sijis).
### Fixed
 - Fix file uploads to Slack channels using raw channel ID (#71, #118) (@sijis).
 - Fix git clone, pip install, and `BOT_EXTRA_BACKEND_DIR` instructions in docs (#85, #119) (@sijis).
 - Render Markdown and enable `mrkdwn_in` in `send_card()` (#42, #121) (@sijis).
 - Fix Markdown converter state leakage/thread safety and preserve `None` field values in `send_card()` (#123) (@sijis).
 - Add attachment `fallback` text and pass `attachments` as a list to support `slack_sdk`'s `chat_postMessage()` signature in `send_card()` (#124) (@sijis).
### Removed
 - Drop support for Python versions below 3.12 (#117) (@sijis).

## [0.3.2] 2025-09-11
### Added
### Changed
 - Update send_message data and allow changing certain things through msg.extras (#112)"
### Fixed
 - Fix bot alternative prefix to support @mention and plain-text. #114 (@nzlosh)

## [0.3.1] 2025-04-02
### Changed
### Fixed
 - Fix document generation. (@nzlosh)

## [0.3.0] 2025-04-02
### Added
 - Added legacy migration documentation (@nzlosh)
 
### Changed
 - refactored user cache to allow organisation level users/bots #95 (@gdelaney)
 - switched files_upload api call (end of life) to files_upload_v2 #109 (@bensodenkamp)

### Fixed
 - setting SlackRoom purpose. (@jcfrt)
 - Fixed channelname raising KeyError: 'is_im'. #103 (@nzlosh)
 - Convert bot alternative prefix to slack mention id. #87 (@colincoghill)

## [0.2.1] 2022-10-02
### Added
 - Send cards to threads, when requested. #76 (@TheJokersThief)
 - Ability to update slack messages. #75 (@TheJokersThief)
 - Allow supplying raw attachments/blocks for messages. #83 (@TheJokersThief)

### Changed
 - refactored repository for setting it up as a pypi package. #82, #89 (@sijis)

### Fixed
 - Ensure ephemeral messages return a ts attribute. #81 (@TheJokersThief)

## [0.2.0] 2022-09-22
### Added
 -  Ability to update slack messages. #75 (@TheJokersThief)
 -  Send cards to threads, when asked. #76 + #79 (@TheJokersThief + @duhow)
### Changed
### Fixed
 - Unable to add add/remove reactions. #66 (@pdkhai)
 - Exception being raised on unsupported Slack events like modal and other Slack GUI events. #72 (@nzlosh)
 - Getting topic for non-existent channel. #73 (@sijis)
 - Bot id lookup for Bot accounts and Slack bot messages #74 (@jcfrt)

### Removed

## [0.1.1] 2021-12-09
### Added
  - Documentation for configuring BOT_ADMIN and BOT_ADMIN_NOTIFICATION.
### Changed
### Fixed
  - Channel mentions caused messages to be silently dropped. #57 (@nzlosh)
### Removed

## [0.1.0] 2021-11-25
### Added
  - changelog file.
  - Github actions for unit tests, codestyle, lint.
  - unit tests.
  - Python 3.10 to unit tets
  - handler for reaction add/remove events.

### Changed
  - Person field returns unique identifier instead of @ usernames which aren't guaranteed to be unique.
    See https://github.com/errbotio/err-backend-slackv3/issues/33 for details.
  - Markdown dependency to pull from github commit that includes slack mention fix.
    See https://github.com/Python-Markdown/markdown/pull/1165 for details.

### Removed
  - Python 3.6 from unit tests.
