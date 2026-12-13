# Evaluating an instruction

Define an observable change. For example, an agent making a local fix might consult the CI guide less often while still running the relevant test. If software can reliably verify a requirement, consider an [automated check](harness.md) first.

## Preparation

- Before running the experiment, record the hypothesis, success criteria, and unacceptable regressions in the [plan](../templates/EVAL.md).
- Include routine tasks, boundary cases, and handoffs. Reserve some examples for testing after revisions.
- Prepare independent tests or assessment criteria. For manual evaluation, hide the instruction variant from reviewers. Before using a model as a judge, compare its assessments with human labels.

## Comparison

Compare the original and revised instructions in separate copies of the same project. Record the model, client, available tools, revision, limits, and environment. Keep requirements, permissions, and tests constant. Prevent access to previous solutions and the reference patch.

To measure context costs, compare loading the entire document at startup, linking to it when relevant, and providing a short instruction. If a variant omits a unique requirement, record that difference because the available information also changes. Preserve all decisions in the actual project.

Randomize run order. Repeat each condition several times. Count errors and timeouts. Study the effect of moving a check from prose into code separately from wording changes.

## Results

Compare correctness, regressions, revisions, time, cost, and input and output tokens for each task. Record which files the agent actually read and how much input came from cache. File size alone cannot establish session token usage.

Save permitted settings, versions, and results. Exclude secrets, private instructions, and other people's data. Identify unavailable metrics. Report the number of distinct tasks, repetitions, and variability. Withhold conclusions if evidence is sparse. Savings cannot justify violating a mandatory requirement.
