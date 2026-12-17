---
name: setup-repository
description: Create the GitHub repository for one AIRAS research and clone it, then hand the user over to a new conversation inside the clone. Use when the user wants to start a new research, including a follow-up to an earlier one ("start a research", "研究を始めたい", "次の研究を始める"), and this conversation is not running inside that research's repository.
---

# Set up the research repository

One research lives in one repository and is carried out in one
conversation opened inside its clone. The agent log is recorded from the
first tool call of that conversation, and this conversation is not part
of it. So this skill only prepares the repository and hands over: do no
research work here, and ask the user nothing about the research beyond
what a repository name needs.

1. **Settle the name.** Ask, in one message, for whatever the user has
   not already given: the GitHub owner (user or organization) and the
   repository name. Propose a name when they have none. The repository
   is public unless the user asks for private.
2. **Create it**: `prepare_repository` with the owner, the name and
   `is_private`. Read `warnings` in the result and tell the user about
   each one instead of continuing past it.
3. **Register the keys**: `set_github_actions_secrets` copies the keys
   in `~/.airas/credentials.json` into the repository's Actions secrets.
   Never read or print the keys yourself. If it refuses because a key is
   missing, tell the user which key to add and stop.
4. **Clone it** with git, using `clone_url` from step 2: into
   `<repository name>/` under the current folder, or next to the current
   folder when the current folder is itself a git repository (a research
   never lives inside another one).
5. **Hand over and stop.** Tell the user, with the absolute path of the
   clone:
   - open that folder as a new conversation (open the folder in the IDE,
     or `cd <path> && claude` in a terminal);
   - there, type `/airas:auto-research` followed by what to research:
     the topic, any papers to build on and, for a follow-up, the earlier
     research's repository. That instruction belongs in the new
     conversation because that is the one being recorded.

**Output**: a repository on GitHub with its secrets set, a clone on
disk, and the user knowing the one command to type next.
