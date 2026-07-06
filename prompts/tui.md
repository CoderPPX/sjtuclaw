## 命令行 UI 界面
App
├── Header (height=1)
│   ├── Title               : SJTUClaw
│   ├── Provider            : OpenAI / Anthropic
│   ├── Model               : Current Model
│   ├── Session             : Current Session
│   └── Runtime Status      : Idle / Thinking / Tool / Streaming ...
│
├── Body
│   ├── Sidebar (width≈30)
│   │   └── TabbedContent
│   │       ├── Sessions
│   │       │   └── ListView
│   │       │       ├── default
│   │       │       ├── coding
│   │       │       └── paper
│   │       │
│   │       ├── Workspace
│   │       │   └── DirectoryTree
│   │       │       ├── README.md
│   │       │       ├── app/
│   │       │       ├── runtime/
│   │       │       └── ...
│   │       │
│   │       ├── Skills
│   │       │   └── ListView
│   │       │       ├── python
│   │       │       ├── report
│   │       │       └── code-review
│   │       │
│   │       ├── Memory
│   │       │   └── ListView
│   │       │       ├── User Memory
│   │       │       ├── Summary
│   │       │       └── Pinned
│   │       │
│   │       ├── Scheduler
│   │       │   └── ListView
│   │       │       ├── Pending
│   │       │       ├── Running
│   │       │       └── Finished
│   │       │
│   │       └── Logs
│   │           └── LogView
│   │
│   └── MainPanel
│       ├── Conversation (VerticalScroll)
│       │   ├── UserMessage
│       │   ├── AssistantMessage
│       │   ├── ToolCallMessage
│       │   ├── ToolResultMessage
│       │   ├── ApprovalMessage
│       │   ├── ErrorMessage
│       │   └── SystemMessage
│       │
│       ├── StatusBar (height=1)
│       │   ├── Runtime Status
│       │   ├── Current Tool
│       │   └── Token Streaming
│       │
│       └── InputArea (height=3)
│           ├── Prompt (>)
│           ├── Multiline Input
│           └── Command Palette Overlay (Hidden by Default)
│
└── Footer (height=1)
    ├── F1 Help
    ├── Ctrl+N Session
    ├── Ctrl+P Command
    ├── Ctrl+L Clear
    └── Ctrl+C Quit


## 运行时 Overlay
Overlay
├── CommandPalette
│   ├── Search Box
│   ├── Command List
│   └── Command Description
│
├── ApprovalDialog
│   ├── Title
│   ├── Requested Action
│   ├── File Preview (Optional)
│   ├── [Approve]
│   └── [Reject]
│
├── ProgressDialog
│   ├── Spinner
│   ├── Current Task
│   └── Cancel (Optional)
│
└── HelpDialog
    ├── Shortcut List
    ├── Slash Commands
    └── Usage


## 各组件关系
Runtime
│
├── SessionManager
│        │
│        └──────────────► Sessions Panel
│
├── WorkspaceManager
│        │
│        └──────────────► Workspace Panel
│
├── MemoryStore
│        │
│        └──────────────► Memory Panel
│
├── SkillRegistry
│        │
│        └──────────────► Skills Panel
│
├── Scheduler
│        │
│        └──────────────► Scheduler Panel
│
├── EventBus
│        │
│        ├──────────────► Conversation
│        ├──────────────► StatusBar
│        ├──────────────► Header
│        ├──────────────► Logs
│        └──────────────► Overlay
│
└── Public API
         ▲
         │
     InputArea
         │
         ▼
      Runtime