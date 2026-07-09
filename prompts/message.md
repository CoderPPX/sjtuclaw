 - "完成goal.md中的任务" (initial goal: build SJTUClaw Steps 0-9)
        - "你有没有真正接入apikey测试"
        - "models.json已经gitignore了所以请你运行完以后不要删除"
        - "写入step7,8,9的doc,然后重新审核step0-5的代码"
        - "严格按照CLAUDE.md中的coding style要求审核并修改代码,同时每一个接口和每一个变量都要type annotation"
        - "按照Qt header风格重命名所有python文件"
        - "在workspace根目录下新建app文件夹，把desktop和frontend合并为app/webgui/"
        - "我的意思是把desktop的代码合并进webgui然后删除desktop文件夹"
        - "完成prompts/cli.md的任务"
        - TUI error paste (CliHeader NoMatches) / "现在tui不可用,请你按照cli.md要求严格检查代码"
        - "重新阅读cli.md和tui.md,重构tui"
        - "/config" / "如何启动gui" / "现在的目录架构是什么?"
        - "你使用了anthropic和openai库是不是直接读取~/.codex和~/.claude的apikey配置,如果是的话请你改为使用models.json的配置"
        - "运行python -m app.cli.app直接退出,没有显示tui"
        - "加入streaming的功能,并在tui中验证" (goal)
        - "使用frontend-design-skill重新设计前端ui"
        - "界面的缩放不对,maximize窗口时页面没有自动变大"
        - "完成prompts/webgui.md中的任务"
        - "警告你:不要把具体代码输出到控制台中!!!"
        - "仍然无法输入中文"
        - "解决webgui无法输入中文的问题" (goal)
        - "检查STEP8.md中的tool功能是否已实现,包括create_file,read_file,edit_file,run_command等功能,如果没有就实现" (Stop hook)
        - "我再次强调:不要把代码输出到控制台!!!!!!!"
        - "检查README.md中的要求是否完成,如果没完成的汇总到控制台告诉我"
        - "创建git新分支"ui"保留cli和webgui等待后续修改,然后在master分支删除cli和webgui.然后优先实现step5和step8的缺失功能"
        - "现在启动webserver打开网页没有ui只显示{...}" -> 选择"把 webgui 恢复到 master"
        - "每次调用工具最后只输出observation但没有输出chatmessage,重新加载网页以后才出现chatmessage"
        - "先上网搜索常见的网页主题,运用frontend-design-skill,生成多个主题(模仿vscode配色等等主题)" (/effort ultracode)
        - 统一 Slash Command（/）能力，所有前端共用 Runtime 层实现，不允许各端重复实现命令逻辑:
            · 任务一: Runtime 层统一 Slash Command（命令注册/搜索/模糊匹配/参数定义/自动补全/命令执行入口）
            · 任务二: 统一 /session new（解析为 CreateSessionIntent；无参前端复用已有 Dialog，有完整参数直接创建）
            · 任务三: Workspace 路径补全（Runtime 统一 Path Completion API；FS 经 Gateway；支持 ~ /相对/绝对、Win/Linux/macOS；仅补全目录）
            · 架构职责: Runtime(框架+Intent，不依赖 UI) / Gateway(本地 FS+RPC) / Frontend(展示+交互)
            · 约束: 各端不得独立命令系统、Runtime 不依赖任何 UI、不重复实现 Session 创建、所有 slash 经 Runtime、所有 FS 经 Gateway、支持未来 /workspace /agent /tool
        - "请你先阅读README.md中的要求,比较你刚才的方案与要求是否冲突,然后拟定方案" (/effort ultracode)
        - "总结README.md中要求实现哪些命令(比如/session等等)"
        - "/goal 实现/memory和/compact和/skill和/exit(但是在网页端忽略/exit)"
        - "提交"
        - "把我所有对你提的要求写入message.md并且提交CLAUDE.md和message.md"