# Product Requirements Document (PRD) - fixy

## 1. Product Overview
The "fixy" product is an AI agent-based system equipped with a Reasoning Loop, consisting of specialized sub-agents optimized for solving simple programming tasks and fixing minor bugs. The project is deployed as a CLI tool built in Python. The tool prioritizes the lowest possible degree of hallucinations by strictly limiting the context provided to the models, operating in an offline environment, and integrating a "Human-in-the-loop" process. The solution minimizes the scope and time of a developer's work - from reporting a defect via a Markdown file to receiving safely formatted, tested (in isolation) code placed on a new branch in a Git repository.

## 2. User Problem
Developers often waste valuable time manually locating minor bugs, compiling faulty environments, and preparing context for them, just to be able to use modern AI models effectively. The main pain points for developers using current tools are: the lack of a structured way to input the problem domain, LLM hallucinations creating unrelated, invasive, or formatting-incorrect changes in other code components, and the necessity to manually test the code after their actions. Users need a trusted, autonomous (but fully verifiable) assistant. This assistant should effectively solve specific and minor problems in a non-invasive way for unrelated code (working on Git branches and environmental isolation) and require interaction from the developer only as a person approving a precise plan and the final result at the very end.

## 3. Functional Requirements
- Task Registration: Task requests (problem definition, proposed solution, and expected results) are accepted as structured information strictly formatted by input Markdown files.
- CLI Architecture: The tool is operated from the terminal, built around the Python framework, ensuring fast operations and native capabilities for overriding prompts from within the application.
- Task Orchestration: The Main Agent (Orchestrator) manages the logic of planning operations after analyzing the input and delegates the breakdown of work to specialized LLM sub-models, adapting their selection to the complexity of the loop stage itself.
- Context Minimization: The system drastically limits the size of the context taken from the project (e.g., using analysis and AST parsing), to reduce noise and model hallucinations.
- Clarification Mode: In the absence of the possibility of building a solid plan based on the input file, a pause will be executed, and a request for clarification will be projected to the user.
- Plan Verification before execution (Human-in-the-loop): The requirement for human acceptance of the resolution steps (Y/N decision) before API resources are used to physically input the code and its rigorous procedure.
- Offline Environment: Guarantee of compiling and testing new code using the repository's dedicated documentation solely in a separated, offline environment and loaded exclusively through the imposed `.env.agent`. No possibility of external leakage during the verification stage.
- Gatekeeper Validation: A distinct from the coding sub-agent (Gatekeeper) that strictly conducts an absolute audit with a generated test correctness log.
- Audit and Decision Reporting: Creation of a detailed operation record (Execution Trace Log), outputting the trace of all developer processing in the system.
- Code Formatter: Enforcing the combination of the finished file by tools for the given language within the project outside the model script (e.g., Prettier, Black) between the scope of the coding assistant, stabilizing how the edits look.
- Loop Expense Control: A Fail-safe feature, i.e., an implemented, hard "task budget" determining the maximum number of the iterative loop. For example: a large pool of attempts for polishing characters and a very strict, minimized number of returns from ruined planned actions forcing operations to halt to save the user's connected LLM API funds.
- Git Management: Performing modifications, committing, and generating output corrected logs and differences to be verified exclusively by a new tool GIT branch, with permanent blocking of the system from automatic merges to the main view of the branch from the main local branch or the main cloud. Modifications are allowed on existing project structures or, upon confirmation, to spawn a new clean project file for specific needs.

## 4. Product Boundaries
- Supported Platforms Scope: The MVP provides functional integration only for repositories based on connected TypeScript, GO, or Python technologies.
- No Automation Metrics and Efficacy Benchmarks: Specific numerical targets, percentage indicator values of rigorous passes, and numerical thresholds evaluating reliability on the environment are strictly omitted from the current iteration of the PRD creation based on decision-making strategy.
- No autonomous merging: Under no circumstances can the agent push logs without a manual review and merge the finished code with the main repository branch structure.
- No Long-Term Memory (Plugin-Ready Principle): The concept of having a permanent vector memory base of the RAG system for repositories has been prepared to consider architectural openness for updates, but the implementation itself, generating embeddings, etc., is strictly physically cut out of the workspace of the CLI application creating the MVP.

## 5. User Stories

- **US-001**
  - **Title:** Declarative input of bug assumptions (Input Request)
  - **Description:** As a developer, I want to fill out a short `.md` file with a structured form to submit a task (problem, repair path, expected result) running it in the CLI without manually typing instructions regarding guidelines, to save and shorten environmental setup time.
  - **Acceptance Criteria:** 
    - The tool recognizes and correctly reads the content of the syntax entered in the input file structures conformant to the markdown format.
    - The Orchestrator receives the saved syntax.

- **US-002**
  - **Title:** Interactive clarification upon lack of precision in input requirements
  - **Description:** As a user, I demand that the application does not blindly proceed with a hallucinated empty or default iteration over the code and asks for details if the developer file contains incorrect or insufficient records.
  - **Acceptance Criteria:**
    - If the markdown data prevents the Orchestrator from preparing a reliable plan, the application pauses agent logic operations.
    - The terminal console awaits a return clarification by displaying a precise prompt directly to the user in the loop to relate to and overwrite missing planning data before moving to the model API step.

- **US-003**
  - **Title:** Process acceptance on Human-in-The-Loop architecture
  - **Description:** As a user, after the Orchestrator has planned, I require the option to accept, reject the file, or raise objections before the budget is escalated to programming agents, to 100 percent agree with and assess the proposed edits and potential new project file paths to be created.
  - **Acceptance Criteria:**
    - The Orchestrator outputs the block of plans straight to view in the CLI terminal.
    - The system with asynchronous suspension allows me to manually and interactively decide what needs to be done, continue (Y), or definitively shut down the system dismissing the actions (N).

- **US-004**
  - **Title:** Safe execution of logic and lack of environmental overwrites (Offline)
  - **Description:** As a user, I do not require repo integration and I fear broken local tests and dependencies, so work must take place behind a hermetic shell, in an isolated and autonomous test environment supporting the verification of commands from compilers extracted by agents from an offline document.
  - **Acceptance Criteria:**
    - Tests pass using environment properties only with the adjusted config file downloaded offline from `.env.agent`.
    - Modules of the running environment initiating build / npm / test do not have direct access to leaks or interaction with the server environment beyond their boundaries.

- **US-005**
  - **Title:** Isolated controller work and logic aesthetics for linters
  - **Description:** As a programmer, I want to be guaranteed that a change in the files has been properly controlled by the Gatekeeper under aesthetic supervision after corrections by a sub-agent so that I don't have to read disorganized code during an assessment review.
  - **Acceptance Criteria:**
    - Connected Prettier and Black launch without errors in a fresh-loop in the CLI.
    - There are no rejections of the visually generated loop layout for the Gatekeeper agent after appropriately formatted imposition on the save in physical and test files following the script interaction with the agent in the code.

- **US-006**
  - **Title:** Virtual allocation of fixing loops to API costs (Retries Limitation)
  - **Description:** As an account developer manager, upon consuming credits in an API model, I desire that the software provides more budget limit for a retry regarding small code blunders, and rejects or doesn't consume thousands of loop iterations in a failure preventing resolution with bugs to protect my platform tokens during coding model outages.
  - **Acceptance Criteria:**
    - The loop log after a retry does not verify extraordinarily limited attempts with errors higher than the maximum attempts firmly set by the developer (assigning a max e.g. 2 or 3 global rearrangements and restrictions per limit). 
    - Halting of assisting operations (Fail-Safe), a terminal error, and termination with a rejected task saving further test iterations in the LLM loop after using the full capacity for the designated task budget.

- **US-007**
  - **Title:** Transparent review of output history in Git and closing Log
  - **Description:** As the final recipient, I must see the full record of the system's "train of thought" and a diff approval option on a safe branch before going to main, and a clean and neat summary at the finish before potential modification.
  - **Acceptance Criteria:**
    - Generates an output operational-decision summary file (Execution Trace Log).
    - The change displays command visualizations of the modification for approval.
    - After approval, the created code lands with a complete commit status on an independent branch purely based on the changes without modifying code not included in the per-task tasks from the markdown.

- **US-008**
  - **Title:** Secure storage of LLM model authorization logins
  - **Description:** As an administrator caring about the security required for a local platform to operate, I demand strict verification of model key identity by the agent hitting the API (e.g. OPENAI_API_KEY) respecting protections preventing reading global environment keys or sharing outside the safely declared authentication zone, in a hidden way that doesn't affect the generated code and provided command pools.
  - **Acceptance Criteria:**
    - The agent refuses by halting planning processes authorization and does not start the model loop, but only throws an informational exception in the CLI forcing correct credentials without holding an authority to log in.
    - The system fetches hidden access variables in `.env.agent` and denies access for compiler processes, local scripts, or tests reviewing from isolated tested code to view, read, or modify the global key space for these variables. The system protects them in favor of running agent-only queries from the Python connection operating module in the Orchestrator.

## 6. Success Metrics
- Conformance with Check Tool Requirements: Always delivering a 100 percent Black or Prettier format for files onto the Branch.
- Blind Prevention of Infinite Loop Breakdowns: Operation of the hard task budget structure safeguards (Task Budget) with a guarantee of reliable emergency cutoff before credit exhaustion (Fail-Safe), functioning behind every impossible scenario of compilation breakdown and defenses on the Gatekeeper model during testing.
