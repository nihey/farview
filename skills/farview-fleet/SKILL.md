---
name: farview-fleet
description: Use when a request involves two or more of the user's other computers, when the user asks for a fleet of agents or one agent per computer, when the same job must run on several machines, or when jobs on different computers should run at the same time.
---

# farview fleet

Several computers at once with farview. The farview skill covers working on one; follow it on each.

## Who does the work

| Situation                                                       | Do                                             |
| --------------------------------------------------------------- | ---------------------------------------------- |
| A few steps on each computer                                    | You alone, one call per computer in each turn  |
| Many steps on each, or the user asked for an agent per computer | One subagent per computer, all started at once |
| No subagents, or work that must go on without you               | One `claude -p` or `codex exec` per computer   |
| That computer has an agent of its own with the files it needs   | Type the job into it there, and look in later  |

Alone is not slower for small jobs: farview works on different computers in parallel, and keeps the order
on each one. Subagents then take the same time and cost about twice as much.

**One agent per computer.** It has one pointer and one keyboard, also with two monitors. Once a subagent
has a computer, leave that computer alone until it reports.

## Start

List the computers first. Give jobs only to those that are ready and allowed, and tell the user at once
about the others; the rest need not wait. Then start all agents in one message, each with a brief like this:

```text
Use the farview skill. Your computer is "office". Use no other.
Job: in the open seating.txt, put Rosa in Nina's place and save it.
Done when: the title has no unsaved mark and table 2 reads "Kei, Maya, Joao, Rosa".
If the screen does not match this, or someone is using it, stop and say what you see.
Report: done or not, what the screen shows now, and what you left open.
```

"Done when" is something to see on the screen. Do not explain how to use farview; the skill does.

## Finish

- Long jobs: start all of them, then come back to each with one long `wait`. Do not watch one while the
  others stand still.
- One failure does not stop the others. Try it once more only if repeating it cannot do harm.
- Report one line per computer: the result, and anything left open or not checked.
