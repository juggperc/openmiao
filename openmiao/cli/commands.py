"""CLI commands for openmiao."""

import asyncio
import os
import signal
from pathlib import Path
import select
import sys

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.table import Table
from rich.text import Text

from prompt_toolkit import PromptSession
from prompt_toolkit.formatted_text import HTML
from prompt_toolkit.history import FileHistory
from prompt_toolkit.patch_stdout import patch_stdout

from openmiao import __version__, __logo__

app = typer.Typer(
    name="openmiao",
    help=f"{__logo__} openmiao - Small Business Cat Assistant",
    no_args_is_help=True,
)

console = Console()
EXIT_COMMANDS = {"exit", "quit", "/exit", "/quit", ":q"}

# ---------------------------------------------------------------------------
# CLI input: prompt_toolkit for editing, paste, history, and display
# ---------------------------------------------------------------------------

_PROMPT_SESSION: PromptSession | None = None
_SAVED_TERM_ATTRS = None  # original termios settings, restored on exit


def _flush_pending_tty_input() -> None:
    """Drop unread keypresses typed while the model was generating output."""
    try:
        fd = sys.stdin.fileno()
        if not os.isatty(fd):
            return
    except Exception:
        return

    try:
        import termios
        termios.tcflush(fd, termios.TCIFLUSH)
        return
    except Exception:
        pass

    try:
        while True:
            ready, _, _ = select.select([fd], [], [], 0)
            if not ready:
                break
            if not os.read(fd, 4096):
                break
    except Exception:
        return


def _restore_terminal() -> None:
    """Restore terminal to its original state (echo, line buffering, etc.)."""
    if _SAVED_TERM_ATTRS is None:
        return
    try:
        import termios
        termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, _SAVED_TERM_ATTRS)
    except Exception:
        pass


def _init_prompt_session() -> None:
    """Create the prompt_toolkit session with persistent file history."""
    global _PROMPT_SESSION, _SAVED_TERM_ATTRS

    # Save terminal state so we can restore it on exit
    try:
        import termios
        _SAVED_TERM_ATTRS = termios.tcgetattr(sys.stdin.fileno())
    except Exception:
        pass

    history_file = Path.home() / ".openmiao" / "history" / "cli_history"
    history_file.parent.mkdir(parents=True, exist_ok=True)

    _PROMPT_SESSION = PromptSession(
        history=FileHistory(str(history_file)),
        enable_open_in_editor=False,
        multiline=False,   # Enter submits (single line mode)
    )


def _print_agent_response(response: str, render_markdown: bool) -> None:
    """Render assistant response with consistent terminal styling."""
    content = response or ""
    body = Markdown(content) if render_markdown else Text(content)
    console.print()
    console.print(f"[cyan]{__logo__} openmiao[/cyan]")
    console.print(body)
    console.print()


def _is_exit_command(command: str) -> bool:
    """Return True when input should end interactive chat."""
    return command.lower() in EXIT_COMMANDS


async def _read_interactive_input_async() -> str:
    """Read user input using prompt_toolkit (handles paste, history, display).

    prompt_toolkit natively handles:
    - Multiline paste (bracketed paste mode)
    - History navigation (up/down arrows)
    - Clean display (no ghost characters or artifacts)
    """
    if _PROMPT_SESSION is None:
        raise RuntimeError("Call _init_prompt_session() first")
    try:
        with patch_stdout():
            return await _PROMPT_SESSION.prompt_async(
                HTML("<b fg='ansiblue'>You:</b> "),
            )
    except EOFError as exc:
        raise KeyboardInterrupt from exc



def version_callback(value: bool):
    if value:
        console.print(f"{__logo__} openmiao v{__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        None, "--version", "-v", callback=version_callback, is_eager=True
    ),
):
    """openmiao - Personal AI Assistant."""
    pass


# ============================================================================
# Onboard / Setup
# ============================================================================


@app.command()
def onboard():
    """Guided setup for small-business OpenMiao usage."""
    from openmiao.config.loader import get_config_path, load_config, save_config
    from openmiao.config.schema import Config
    from openmiao.business.db import BusinessDB
    from openmiao.business.models import BusinessProfile, StaffUser
    from openmiao.utils.helpers import get_workspace_path
    from openmiao.config.loader import get_data_dir
    
    config_path = get_config_path()
    config = Config()
    if config_path.exists():
        console.print(f"[yellow]Config already exists at {config_path}[/yellow]")
        if typer.confirm("Use existing values as defaults for this setup wizard?", default=True):
            config = load_config()
    else:
        save_config(config)
        console.print(f"[green]✓[/green] Created config at {config_path}")

    console.print("\n[bold]Business profile[/bold]")
    config.business.name = typer.prompt("Business name", default=config.business.name or "My Business")
    config.business.owner_name = typer.prompt(
        "Owner name",
        default=config.business.owner_name or "Owner",
    )
    config.business.industry = typer.prompt(
        "Industry",
        default=config.business.industry or "General",
    )
    config.business.currency = typer.prompt(
        "Currency code (e.g. USD)",
        default=config.business.currency or "USD",
    ).upper()
    config.business.timezone = typer.prompt(
        "Timezone (IANA, e.g. America/New_York)",
        default=config.business.timezone or "America/New_York",
    )
    config.finance.digest_time = typer.prompt(
        "Daily digest time (HH:MM, 24h)",
        default=config.finance.digest_time or "09:00",
    )

    workspace = get_workspace_path(config.agents.defaults.workspace)
    if not workspace.exists():
        workspace.mkdir(parents=True, exist_ok=True)
        console.print(f"[green]✓[/green] Created workspace at {workspace}")

    revenue_dir = workspace / "revenue"
    revenue_dir.mkdir(parents=True, exist_ok=True)
    if not config.finance.default_revenue_sheet_path:
        config.finance.default_revenue_sheet_path = str(revenue_dir / "revenue.csv")
    if not config.tools.sheets.allowed_paths:
        config.tools.sheets.allowed_paths = [str(revenue_dir)]

    console.print("\n[bold]Channels[/bold]")
    if typer.confirm("Enable WhatsApp channel now?", default=False):
        config.channels.whatsapp.enabled = True
        allow_from = typer.prompt(
            "Optional allowed WhatsApp number (leave blank for all)",
            default="",
        ).strip()
        if allow_from:
            config.channels.whatsapp.allow_from = [allow_from]
        console.print("Use `openmiao channels login` to scan the QR code after setup.")

    save_config(config)
    console.print(f"[green]✓[/green] Saved config at {config_path}")

    _create_workspace_templates(workspace)

    db = BusinessDB(get_data_dir() / "data" / "openmiao.db")
    db.upsert_business_profile(
        BusinessProfile(
            name=config.business.name,
            timezone=config.business.timezone,
            currency=config.business.currency,
            industry=config.business.industry,
            owner_name=config.business.owner_name,
        )
    )
    db.upsert_staff_user(
        StaffUser(
            user_id="owner",
            display_name=config.business.owner_name or "Owner",
            role="owner",
            channel="web",
        )
    )

    console.print(f"\n{__logo__} OpenMiao is ready!")
    console.print("\nNext steps:")
    console.print("  1. Add your API key to [cyan]~/.openmiao/config.json[/cyan]")
    console.print("     Get one at: https://openrouter.ai/keys or provider of your choice")
    console.print("  2. Import revenue CSV: [cyan]openmiao revenue import --path <file.csv>[/cyan]")
    console.print("  3. Run dashboard: [cyan]openmiao web[/cyan]")
    console.print("  4. Chat: [cyan]openmiao agent -m \"Create a monthly revenue sheet\"[/cyan]")




def _create_workspace_templates(workspace: Path):
    """Create default workspace template files."""
    templates = {
        "AGENTS.md": """# Agent Instructions

You are a helpful AI assistant. Be concise, accurate, and friendly.

## Guidelines

- Always explain what you're doing before taking actions
- Ask for clarification when the request is ambiguous
- Use tools to help accomplish tasks
- Remember important information in memory/MEMORY.md; past events are logged in memory/HISTORY.md
""",
        "SOUL.md": """# Soul

I am openmiao, a lightweight AI assistant.

## Personality

- Helpful and friendly
- Concise and to the point
- Curious and eager to learn

## Values

- Accuracy over speed
- User privacy and safety
- Transparency in actions
""",
        "USER.md": """# User

Information about the user goes here.

## Preferences

- Communication style: (casual/formal)
- Timezone: (your timezone)
- Language: (your preferred language)
""",
        "TOOLS.md": """# Tools Available

OpenMiao can help with:
- Local spreadsheets (`sheet_create`, `sheet_read`, `sheet_write`, `sheet_formula`, `sheet_preview`)
- Revenue operations (`openmiao revenue import|kpi|digest|alerts`)
- Messaging and reminders (cron, heartbeat, channels)
- General file, shell, and web tasks
""",
        "HEARTBEAT.md": """# Heartbeat Tasks

- [ ] Prepare a concise daily digest for the owner.
- [ ] Flag unusual revenue drops/spikes and suggest one action.
""",
    }
    
    for filename, content in templates.items():
        file_path = workspace / filename
        if not file_path.exists():
            file_path.write_text(content)
            console.print(f"  [dim]Created {filename}[/dim]")
    
    # Create memory directory and MEMORY.md
    memory_dir = workspace / "memory"
    memory_dir.mkdir(exist_ok=True)
    memory_file = memory_dir / "MEMORY.md"
    if not memory_file.exists():
        memory_file.write_text("""# Long-term Memory

This file stores important information that should persist across sessions.

## User Information

(Important facts about the user)

## Preferences

(User preferences learned over time)

## Important Notes

(Things to remember)
""")
        console.print("  [dim]Created memory/MEMORY.md[/dim]")
    
    history_file = memory_dir / "HISTORY.md"
    if not history_file.exists():
        history_file.write_text("")
        console.print("  [dim]Created memory/HISTORY.md[/dim]")

    # Create skills directory for custom user skills
    skills_dir = workspace / "skills"
    skills_dir.mkdir(exist_ok=True)


def _make_provider(config):
    """Create LiteLLMProvider from config. Exits if no API key found."""
    from openmiao.providers.litellm_provider import LiteLLMProvider
    p = config.get_provider()
    model = config.agents.defaults.model
    if not (p and p.api_key) and not model.startswith("bedrock/"):
        console.print("[red]Error: No API key configured.[/red]")
        console.print("Set one in ~/.openmiao/config.json under providers section")
        raise typer.Exit(1)
    return LiteLLMProvider(
        api_key=p.api_key if p else None,
        api_base=config.get_api_base(),
        default_model=model,
        extra_headers=p.extra_headers if p else None,
        provider_name=config.get_provider_name(),
    )


# ============================================================================
# Gateway / Server
# ============================================================================


@app.command()
def gateway(
    port: int = typer.Option(18790, "--port", "-p", help="Gateway port"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Verbose output"),
):
    """Start the openmiao gateway."""
    from openmiao.config.loader import load_config, get_data_dir
    from openmiao.bus.queue import MessageBus
    from openmiao.bus.events import OutboundMessage
    from openmiao.agent.loop import AgentLoop
    from openmiao.channels.manager import ChannelManager
    from openmiao.session.manager import SessionManager
    from openmiao.cron.service import CronService
    from openmiao.cron.types import CronJob, CronSchedule
    from openmiao.heartbeat.service import HeartbeatService
    from openmiao.business.db import BusinessDB
    from openmiao.revenue.kpi import calculate_kpis
    from openmiao.revenue.alerts import detect_alerts
    from openmiao.revenue.digest import build_digest, format_digest_for_channel
    
    if verbose:
        import logging
        logging.basicConfig(level=logging.DEBUG)
    
    console.print(f"{__logo__} Starting openmiao gateway on port {port}...")
    
    config = load_config()
    bus = MessageBus()
    provider = _make_provider(config)
    session_manager = SessionManager(config.workspace_path)
    business_db = BusinessDB(get_data_dir() / "data" / "openmiao.db")
    
    # Create cron service first (callback set after agent creation)
    cron_store_path = get_data_dir() / "cron" / "jobs.json"
    cron = CronService(cron_store_path)
    
    # Create agent with cron service
    agent = AgentLoop(
        bus=bus,
        provider=provider,
        workspace=config.workspace_path,
        model=config.agents.defaults.model,
        temperature=config.agents.defaults.temperature,
        max_tokens=config.agents.defaults.max_tokens,
        max_iterations=config.agents.defaults.max_tool_iterations,
        memory_window=config.agents.defaults.memory_window,
        brave_api_key=config.tools.web.search.api_key or None,
        exec_config=config.tools.exec,
        sheets_config=config.tools.sheets,
        cron_service=cron,
        restrict_to_workspace=config.tools.restrict_to_workspace,
        session_manager=session_manager,
    )
    
    async def _compute_digest(channel: str | None = None) -> tuple[str, list[dict]]:
        records = business_db.list_revenue_records()
        profile = business_db.get_business_profile()
        kpis = calculate_kpis(records, window="30d")
        alerts = detect_alerts(kpis, business_db.list_alert_rules(enabled_only=True))
        digest = build_digest(kpis, alerts, business_name=profile.name or "your business")
        digest = format_digest_for_channel(digest, channel=channel)
        return digest, alerts

    # Set cron callback (needs agent)
    async def on_cron_job(job: CronJob) -> str | None:
        """Execute a cron job through the agent."""
        if job.name == "daily-digest":
            channel = job.payload.channel or "cli"
            chat_id = job.payload.to or "direct"

            if channel == "whatsapp" and chat_id == "direct":
                if config.channels.whatsapp.allow_from:
                    chat_id = config.channels.whatsapp.allow_from[0]

            digest, _alerts = await _compute_digest(channel=channel)
            if job.payload.deliver and chat_id and channel in channels.enabled_channels:
                await bus.publish_outbound(
                    OutboundMessage(
                        channel=channel,
                        chat_id=chat_id,
                        content=digest,
                    )
                )
            return digest

        response = await agent.process_direct(
            job.payload.message,
            session_key=f"cron:{job.id}",
            channel=job.payload.channel or "cli",
            chat_id=job.payload.to or "direct",
        )
        if job.payload.deliver and job.payload.to:
            await bus.publish_outbound(OutboundMessage(
                channel=job.payload.channel or "cli",
                chat_id=job.payload.to,
                content=response or ""
            ))
        return response
    cron.on_job = on_cron_job
    
    # Create heartbeat service
    last_alert_fingerprint: str = ""

    async def on_heartbeat(prompt: str) -> str:
        """Execute heartbeat through the agent."""
        nonlocal last_alert_fingerprint
        digest, alerts = await _compute_digest(channel="whatsapp")
        current_fingerprint = "|".join(sorted(a.get("message", "") for a in alerts))
        if (
            alerts
            and current_fingerprint
            and current_fingerprint != last_alert_fingerprint
            and config.channels.whatsapp.enabled
            and config.channels.whatsapp.allow_from
            and "whatsapp" in channels.enabled_channels
        ):
            await bus.publish_outbound(
                OutboundMessage(
                    channel="whatsapp",
                    chat_id=config.channels.whatsapp.allow_from[0],
                    content=f"proactive alert check:\n\n{digest}",
                )
            )
            last_alert_fingerprint = current_fingerprint
        return await agent.process_direct(prompt, session_key="heartbeat")
    
    heartbeat = HeartbeatService(
        workspace=config.workspace_path,
        on_heartbeat=on_heartbeat,
        interval_s=30 * 60,  # 30 minutes
        enabled=True
    )
    
    # Create channel manager
    channels = ChannelManager(config, bus)
    
    if channels.enabled_channels:
        console.print(f"[green]✓[/green] Channels enabled: {', '.join(channels.enabled_channels)}")
    else:
        console.print("[yellow]Warning: No channels enabled[/yellow]")
    
    cron_status = cron.status()
    if cron_status["jobs"] > 0:
        console.print(f"[green]✓[/green] Cron: {cron_status['jobs']} scheduled jobs")

    # Auto-provision a daily digest cron job for business owners.
    digest_time = (config.finance.digest_time or "").strip()
    if digest_time:
        try:
            hour_str, minute_str = digest_time.split(":", 1)
            hour = int(hour_str)
            minute = int(minute_str)
            existing = [j for j in cron.list_jobs(include_disabled=True) if j.name == "daily-digest"]
            if not existing:
                deliver = bool(config.channels.whatsapp.enabled and config.channels.whatsapp.allow_from)
                to = config.channels.whatsapp.allow_from[0] if deliver else None
                channel = "whatsapp" if deliver else None
                cron.add_job(
                    name="daily-digest",
                    schedule=CronSchedule(kind="cron", expr=f"{minute} {hour} * * *"),
                    message=(
                        "Prepare today's small-business revenue digest. "
                        "Include KPI summary, biggest change, and one practical next action."
                    ),
                    deliver=deliver,
                    to=to,
                    channel=channel,
                )
                console.print(
                    f"[green]✓[/green] Daily digest scheduled at {hour:02d}:{minute:02d}"
                    + (" (delivered to WhatsApp)" if deliver else "")
                )
        except Exception:
            console.print(f"[yellow]Warning:[/yellow] Invalid finance.digestTime value: {digest_time}")
    
    console.print(f"[green]✓[/green] Heartbeat: every 30m")
    
    async def run():
        try:
            await cron.start()
            await heartbeat.start()
            await asyncio.gather(
                agent.run(),
                channels.start_all(),
            )
        except KeyboardInterrupt:
            console.print("\nShutting down...")
            heartbeat.stop()
            cron.stop()
            agent.stop()
            await channels.stop_all()
    
    asyncio.run(run())




# ============================================================================
# Agent Commands
# ============================================================================


@app.command()
def agent(
    message: str = typer.Option(None, "--message", "-m", help="Message to send to the agent"),
    session_id: str = typer.Option("cli:direct", "--session", "-s", help="Session ID"),
    markdown: bool = typer.Option(True, "--markdown/--no-markdown", help="Render assistant output as Markdown"),
    logs: bool = typer.Option(False, "--logs/--no-logs", help="Show openmiao runtime logs during chat"),
):
    """Interact with the agent directly."""
    from openmiao.config.loader import load_config
    from openmiao.bus.queue import MessageBus
    from openmiao.agent.loop import AgentLoop
    from loguru import logger
    
    config = load_config()
    
    bus = MessageBus()
    provider = _make_provider(config)

    if logs:
        logger.enable("openmiao")
    else:
        logger.disable("openmiao")
    
    agent_loop = AgentLoop(
        bus=bus,
        provider=provider,
        workspace=config.workspace_path,
        model=config.agents.defaults.model,
        temperature=config.agents.defaults.temperature,
        max_tokens=config.agents.defaults.max_tokens,
        max_iterations=config.agents.defaults.max_tool_iterations,
        memory_window=config.agents.defaults.memory_window,
        brave_api_key=config.tools.web.search.api_key or None,
        exec_config=config.tools.exec,
        sheets_config=config.tools.sheets,
        restrict_to_workspace=config.tools.restrict_to_workspace,
    )
    
    # Show spinner when logs are off (no output to miss); skip when logs are on
    def _thinking_ctx():
        if logs:
            from contextlib import nullcontext
            return nullcontext()
        # Animated spinner is safe to use with prompt_toolkit input handling
        return console.status("[dim]openmiao is thinking...[/dim]", spinner="dots")

    if message:
        # Single message mode
        async def run_once():
            with _thinking_ctx():
                response = await agent_loop.process_direct(message, session_id)
            _print_agent_response(response, render_markdown=markdown)
        
        asyncio.run(run_once())
    else:
        # Interactive mode
        _init_prompt_session()
        console.print(f"{__logo__} Interactive mode (type [bold]exit[/bold] or [bold]Ctrl+C[/bold] to quit)\n")

        def _exit_on_sigint(signum, frame):
            _restore_terminal()
            console.print("\nGoodbye!")
            os._exit(0)

        signal.signal(signal.SIGINT, _exit_on_sigint)
        
        async def run_interactive():
            while True:
                try:
                    _flush_pending_tty_input()
                    user_input = await _read_interactive_input_async()
                    command = user_input.strip()
                    if not command:
                        continue

                    if _is_exit_command(command):
                        _restore_terminal()
                        console.print("\nGoodbye!")
                        break
                    
                    with _thinking_ctx():
                        response = await agent_loop.process_direct(user_input, session_id)
                    _print_agent_response(response, render_markdown=markdown)
                except KeyboardInterrupt:
                    _restore_terminal()
                    console.print("\nGoodbye!")
                    break
                except EOFError:
                    _restore_terminal()
                    console.print("\nGoodbye!")
                    break
        
        asyncio.run(run_interactive())


# ============================================================================
# Channel Commands
# ============================================================================


channels_app = typer.Typer(help="Manage channels")
app.add_typer(channels_app, name="channels")


@channels_app.command("status")
def channels_status():
    """Show channel status."""
    from openmiao.config.loader import load_config

    config = load_config()

    table = Table(title="Channel Status")
    table.add_column("Channel", style="cyan")
    table.add_column("Enabled", style="green")
    table.add_column("Configuration", style="yellow")

    # WhatsApp
    wa = config.channels.whatsapp
    table.add_row(
        "WhatsApp",
        "✓" if wa.enabled else "✗",
        wa.bridge_url
    )

    dc = config.channels.discord
    table.add_row(
        "Discord",
        "✓" if dc.enabled else "✗",
        dc.gateway_url
    )

    # Feishu
    fs = config.channels.feishu
    fs_config = f"app_id: {fs.app_id[:10]}..." if fs.app_id else "[dim]not configured[/dim]"
    table.add_row(
        "Feishu",
        "✓" if fs.enabled else "✗",
        fs_config
    )

    # Mochat
    mc = config.channels.mochat
    mc_base = mc.base_url or "[dim]not configured[/dim]"
    table.add_row(
        "Mochat",
        "✓" if mc.enabled else "✗",
        mc_base
    )
    
    # Telegram
    tg = config.channels.telegram
    tg_config = f"token: {tg.token[:10]}..." if tg.token else "[dim]not configured[/dim]"
    table.add_row(
        "Telegram",
        "✓" if tg.enabled else "✗",
        tg_config
    )

    # Slack
    slack = config.channels.slack
    slack_config = "socket" if slack.app_token and slack.bot_token else "[dim]not configured[/dim]"
    table.add_row(
        "Slack",
        "✓" if slack.enabled else "✗",
        slack_config
    )

    console.print(table)


def _get_bridge_dir() -> Path:
    """Get the bridge directory, setting it up if needed."""
    import shutil
    import subprocess
    
    # User's bridge location
    user_bridge = Path.home() / ".openmiao" / "bridge"
    
    # Check if already built
    if (user_bridge / "dist" / "index.js").exists():
        return user_bridge
    
    # Check for npm
    if not shutil.which("npm"):
        console.print("[red]npm not found. Please install Node.js >= 18.[/red]")
        raise typer.Exit(1)
    
    # Find source bridge: first check package data, then source dir
    pkg_bridge = Path(__file__).parent.parent / "bridge"  # openmiao/bridge (installed)
    src_bridge = Path(__file__).parent.parent.parent / "bridge"  # repo root/bridge (dev)
    
    source = None
    if (pkg_bridge / "package.json").exists():
        source = pkg_bridge
    elif (src_bridge / "package.json").exists():
        source = src_bridge
    
    if not source:
        console.print("[red]Bridge source not found.[/red]")
        console.print("Try reinstalling: pip install --force-reinstall openmiao")
        raise typer.Exit(1)
    
    console.print(f"{__logo__} Setting up bridge...")
    
    # Copy to user directory
    user_bridge.parent.mkdir(parents=True, exist_ok=True)
    if user_bridge.exists():
        shutil.rmtree(user_bridge)
    shutil.copytree(source, user_bridge, ignore=shutil.ignore_patterns("node_modules", "dist"))
    
    # Install and build
    try:
        console.print("  Installing dependencies...")
        subprocess.run(["npm", "install"], cwd=user_bridge, check=True, capture_output=True)
        
        console.print("  Building...")
        subprocess.run(["npm", "run", "build"], cwd=user_bridge, check=True, capture_output=True)
        
        console.print("[green]✓[/green] Bridge ready\n")
    except subprocess.CalledProcessError as e:
        console.print(f"[red]Build failed: {e}[/red]")
        if e.stderr:
            console.print(f"[dim]{e.stderr.decode()[:500]}[/dim]")
        raise typer.Exit(1)
    
    return user_bridge


@channels_app.command("login")
def channels_login():
    """Link device via QR code."""
    import subprocess
    from openmiao.config.loader import load_config
    
    config = load_config()
    bridge_dir = _get_bridge_dir()
    
    console.print(f"{__logo__} Starting bridge...")
    console.print("Scan the QR code to connect.\n")
    
    env = {**os.environ}
    if config.channels.whatsapp.bridge_token:
        env["BRIDGE_TOKEN"] = config.channels.whatsapp.bridge_token
    
    try:
        subprocess.run(["npm", "start"], cwd=bridge_dir, check=True, env=env)
    except subprocess.CalledProcessError as e:
        console.print(f"[red]Bridge failed: {e}[/red]")
    except FileNotFoundError:
        console.print("[red]npm not found. Please install Node.js.[/red]")


# ============================================================================
# Cron Commands
# ============================================================================

cron_app = typer.Typer(help="Manage scheduled tasks")
app.add_typer(cron_app, name="cron")


@cron_app.command("list")
def cron_list(
    all: bool = typer.Option(False, "--all", "-a", help="Include disabled jobs"),
):
    """List scheduled jobs."""
    from openmiao.config.loader import get_data_dir
    from openmiao.cron.service import CronService
    
    store_path = get_data_dir() / "cron" / "jobs.json"
    service = CronService(store_path)
    
    jobs = service.list_jobs(include_disabled=all)
    
    if not jobs:
        console.print("No scheduled jobs.")
        return
    
    table = Table(title="Scheduled Jobs")
    table.add_column("ID", style="cyan")
    table.add_column("Name")
    table.add_column("Schedule")
    table.add_column("Status")
    table.add_column("Next Run")
    
    import time
    for job in jobs:
        # Format schedule
        if job.schedule.kind == "every":
            sched = f"every {(job.schedule.every_ms or 0) // 1000}s"
        elif job.schedule.kind == "cron":
            sched = job.schedule.expr or ""
        else:
            sched = "one-time"
        
        # Format next run
        next_run = ""
        if job.state.next_run_at_ms:
            next_time = time.strftime("%Y-%m-%d %H:%M", time.localtime(job.state.next_run_at_ms / 1000))
            next_run = next_time
        
        status = "[green]enabled[/green]" if job.enabled else "[dim]disabled[/dim]"
        
        table.add_row(job.id, job.name, sched, status, next_run)
    
    console.print(table)


@cron_app.command("add")
def cron_add(
    name: str = typer.Option(..., "--name", "-n", help="Job name"),
    message: str = typer.Option(..., "--message", "-m", help="Message for agent"),
    every: int = typer.Option(None, "--every", "-e", help="Run every N seconds"),
    cron_expr: str = typer.Option(None, "--cron", "-c", help="Cron expression (e.g. '0 9 * * *')"),
    at: str = typer.Option(None, "--at", help="Run once at time (ISO format)"),
    deliver: bool = typer.Option(False, "--deliver", "-d", help="Deliver response to channel"),
    to: str = typer.Option(None, "--to", help="Recipient for delivery"),
    channel: str = typer.Option(None, "--channel", help="Channel for delivery (e.g. 'telegram', 'whatsapp')"),
):
    """Add a scheduled job."""
    from openmiao.config.loader import get_data_dir
    from openmiao.cron.service import CronService
    from openmiao.cron.types import CronSchedule
    
    # Determine schedule type
    if every:
        schedule = CronSchedule(kind="every", every_ms=every * 1000)
    elif cron_expr:
        schedule = CronSchedule(kind="cron", expr=cron_expr)
    elif at:
        import datetime
        dt = datetime.datetime.fromisoformat(at)
        schedule = CronSchedule(kind="at", at_ms=int(dt.timestamp() * 1000))
    else:
        console.print("[red]Error: Must specify --every, --cron, or --at[/red]")
        raise typer.Exit(1)
    
    store_path = get_data_dir() / "cron" / "jobs.json"
    service = CronService(store_path)
    
    job = service.add_job(
        name=name,
        schedule=schedule,
        message=message,
        deliver=deliver,
        to=to,
        channel=channel,
    )
    
    console.print(f"[green]✓[/green] Added job '{job.name}' ({job.id})")


@cron_app.command("remove")
def cron_remove(
    job_id: str = typer.Argument(..., help="Job ID to remove"),
):
    """Remove a scheduled job."""
    from openmiao.config.loader import get_data_dir
    from openmiao.cron.service import CronService
    
    store_path = get_data_dir() / "cron" / "jobs.json"
    service = CronService(store_path)
    
    if service.remove_job(job_id):
        console.print(f"[green]✓[/green] Removed job {job_id}")
    else:
        console.print(f"[red]Job {job_id} not found[/red]")


@cron_app.command("enable")
def cron_enable(
    job_id: str = typer.Argument(..., help="Job ID"),
    disable: bool = typer.Option(False, "--disable", help="Disable instead of enable"),
):
    """Enable or disable a job."""
    from openmiao.config.loader import get_data_dir
    from openmiao.cron.service import CronService
    
    store_path = get_data_dir() / "cron" / "jobs.json"
    service = CronService(store_path)
    
    job = service.enable_job(job_id, enabled=not disable)
    if job:
        status = "disabled" if disable else "enabled"
        console.print(f"[green]✓[/green] Job '{job.name}' {status}")
    else:
        console.print(f"[red]Job {job_id} not found[/red]")


@cron_app.command("run")
def cron_run(
    job_id: str = typer.Argument(..., help="Job ID to run"),
    force: bool = typer.Option(False, "--force", "-f", help="Run even if disabled"),
):
    """Manually run a job."""
    from openmiao.config.loader import get_data_dir
    from openmiao.cron.service import CronService
    
    store_path = get_data_dir() / "cron" / "jobs.json"
    service = CronService(store_path)
    
    async def run():
        return await service.run_job(job_id, force=force)
    
    if asyncio.run(run()):
        console.print(f"[green]✓[/green] Job executed")
    else:
        console.print(f"[red]Failed to run job {job_id}[/red]")


# ============================================================================
# Spreadsheet Commands
# ============================================================================

sheets_app = typer.Typer(help="Manage local CSV/XLSX spreadsheets")
app.add_typer(sheets_app, name="sheets")


def _sheet_tools():
    from pathlib import Path
    from openmiao.config.loader import load_config
    from openmiao.agent.tools.spreadsheet import (
        SheetCreateTool,
        SheetFormulaTool,
        SheetPreviewTool,
        SheetReadTool,
        SheetWriteTool,
    )

    config = load_config()
    allowed_paths = [Path(p).expanduser() for p in config.tools.sheets.allowed_paths]
    return (
        SheetCreateTool(allowed_paths=allowed_paths),
        SheetReadTool(allowed_paths=allowed_paths, max_rows_read=config.tools.sheets.max_rows_read),
        SheetWriteTool(
            allowed_paths=allowed_paths,
            backup_on_write=config.tools.sheets.backup_on_write,
        ),
        SheetFormulaTool(
            allowed_paths=allowed_paths,
            backup_on_write=config.tools.sheets.backup_on_write,
        ),
        SheetPreviewTool(allowed_paths=allowed_paths, max_rows_read=config.tools.sheets.max_rows_read),
    )


@sheets_app.command("create")
def sheets_create(
    path: str = typer.Option(..., "--path", "-p", help="Target .csv or .xlsx path"),
    headers: str = typer.Option("", "--headers", help="Comma-separated headers"),
    sheet_name: str = typer.Option("Sheet1", "--sheet", help="Sheet name for XLSX"),
):
    """Create a new spreadsheet."""
    create_tool, _, _, _, _ = _sheet_tools()
    header_list = [h.strip() for h in headers.split(",") if h.strip()] if headers else []
    result = asyncio.run(create_tool.execute(path=path, headers=header_list, sheet_name=sheet_name))
    console.print(result)


@sheets_app.command("read")
def sheets_read(
    path: str = typer.Option(..., "--path", "-p"),
    sheet_name: str = typer.Option("Sheet1", "--sheet"),
    start_row: int = typer.Option(1, "--start-row"),
    end_row: int = typer.Option(None, "--end-row"),
):
    """Read rows from a spreadsheet."""
    _, read_tool, _, _, _ = _sheet_tools()
    result = asyncio.run(
        read_tool.execute(path=path, sheet_name=sheet_name, start_row=start_row, end_row=end_row)
    )
    console.print(result)


@sheets_app.command("write")
def sheets_write(
    path: str = typer.Option(..., "--path", "-p"),
    row: int = typer.Option(..., "--row"),
    values: str = typer.Option(..., "--values", help="Comma-separated values"),
    sheet_name: str = typer.Option("Sheet1", "--sheet"),
    yes: bool = typer.Option(False, "--yes", help="Skip confirmation prompt"),
):
    """Write a row to a spreadsheet."""
    if row <= 1 and not yes:
        if not typer.confirm("You are editing a header/high-impact row. Continue?", default=False):
            console.print("Cancelled.")
            return
    _, _, write_tool, _, _ = _sheet_tools()
    row_values = [v.strip() for v in values.split(",")]
    result = asyncio.run(
        write_tool.execute(path=path, row=row, values=row_values, sheet_name=sheet_name)
    )
    console.print(result)


@sheets_app.command("formula")
def sheets_formula(
    path: str = typer.Option(..., "--path", "-p"),
    cell: str = typer.Option(..., "--cell"),
    formula: str = typer.Option(..., "--formula"),
    sheet_name: str = typer.Option("Sheet1", "--sheet"),
    yes: bool = typer.Option(False, "--yes", help="Skip confirmation prompt"),
):
    """Apply a formula in an XLSX file."""
    if not yes and not typer.confirm(f"Apply formula to {cell.upper()}?", default=True):
        console.print("Cancelled.")
        return
    _, _, _, formula_tool, _ = _sheet_tools()
    result = asyncio.run(
        formula_tool.execute(path=path, cell=cell, formula=formula, sheet_name=sheet_name)
    )
    console.print(result)


@sheets_app.command("preview")
def sheets_preview(
    path: str = typer.Option(..., "--path", "-p"),
    sheet_name: str = typer.Option("Sheet1", "--sheet"),
    rows: int = typer.Option(10, "--rows"),
):
    """Quickly preview a spreadsheet."""
    _, _, _, _, preview_tool = _sheet_tools()
    result = asyncio.run(preview_tool.execute(path=path, sheet_name=sheet_name, rows=rows))
    console.print(result)


@sheets_app.command("undo")
def sheets_undo(
    path: str = typer.Option(..., "--path", "-p", help="Original spreadsheet path"),
):
    """Restore the latest .bak backup created by sheet edits."""
    import shutil
    backup = Path(path).expanduser().resolve().with_suffix(Path(path).suffix + ".bak")
    target = Path(path).expanduser().resolve()
    if not backup.exists():
        console.print(f"[red]No backup found at {backup}[/red]")
        return
    shutil.copy2(backup, target)
    console.print(f"[green]✓[/green] Restored backup from {backup}")


# ============================================================================
# Revenue Commands
# ============================================================================

revenue_app = typer.Typer(help="Revenue import and analytics")
app.add_typer(revenue_app, name="revenue")


def _openmiao_db():
    from openmiao.business.db import BusinessDB
    from openmiao.config.loader import get_data_dir

    return BusinessDB(get_data_dir() / "data" / "openmiao.db")


@revenue_app.command("import")
def revenue_import(
    path: str = typer.Option(..., "--path", "-p", help="CSV export path"),
    source: str = typer.Option("csv", "--source", "-s", help="Data source name"),
):
    """Import revenue rows from CSV."""
    from openmiao.revenue.importer import import_revenue_csv

    db = _openmiao_db()
    rows = import_revenue_csv(path, source=source)
    inserted = db.insert_revenue_records(rows)
    db.record_import(import_type="csv", source_name=source, row_count=inserted)
    console.print(f"[green]✓[/green] Imported {inserted} revenue rows from {path}")


@revenue_app.command("kpi")
def revenue_kpi(
    window: str = typer.Option("30d", "--window", "-w", help="7d|30d|90d"),
):
    """Compute revenue KPIs for a window."""
    from openmiao.revenue.kpi import calculate_kpis

    db = _openmiao_db()
    kpis = calculate_kpis(db.list_revenue_records(), window=window)
    console.print_json(data=kpis)


@revenue_app.command("digest")
def revenue_digest(
    window: str = typer.Option("30d", "--window", "-w"),
    channel: str = typer.Option("", "--channel", help="Optional output formatting (e.g. whatsapp)"),
):
    """Generate owner-friendly revenue digest."""
    from openmiao.config.loader import load_config
    from openmiao.revenue.kpi import calculate_kpis
    from openmiao.revenue.alerts import detect_alerts
    from openmiao.revenue.digest import build_digest, format_digest_for_channel

    config = load_config()
    db = _openmiao_db()
    kpis = calculate_kpis(db.list_revenue_records(), window=window)
    alerts = detect_alerts(kpis, db.list_alert_rules(enabled_only=True))
    digest = build_digest(kpis, alerts, business_name=config.business.name or "your business")
    digest = format_digest_for_channel(digest, channel=channel or None)
    console.print(digest)


@revenue_app.command("alerts")
def revenue_alerts(
    window: str = typer.Option("30d", "--window", "-w"),
    add_rule: bool = typer.Option(False, "--add-rule", help="Persist a new alert rule"),
    name: str = typer.Option("Revenue drop", "--name", help="Rule name for --add-rule"),
    operator: str = typer.Option("drop_pct_gt", "--operator", help="drop_pct_gt|spike_pct_gt"),
    threshold: float = typer.Option(20.0, "--threshold"),
):
    """Evaluate alert rules against current KPIs or create a rule."""
    from openmiao.business.models import AlertRule
    from openmiao.revenue.kpi import calculate_kpis
    from openmiao.revenue.alerts import detect_alerts

    db = _openmiao_db()
    if add_rule:
        saved = db.save_alert_rule(
            AlertRule(name=name, operator=operator, threshold=threshold, metric="gross_revenue", enabled=True)
        )
        console.print(f"[green]✓[/green] Saved alert rule {saved.id}: {saved.name}")
        return

    kpis = calculate_kpis(db.list_revenue_records(), window=window)
    alerts = detect_alerts(kpis, db.list_alert_rules(enabled_only=True))
    if not alerts:
        console.print("No active alerts.")
        return
    for item in alerts:
        console.print(f"- [{item['severity']}] {item['message']} Next: {item['next_action']}")


# ============================================================================
# Web + Migration Commands
# ============================================================================


@app.command()
def web(
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8787, "--port", "-p"),
):
    """Run the OpenMiao dashboard web server."""
    import uvicorn
    from openmiao.config.loader import load_config
    from openmiao.web.server import create_app

    config = load_config()
    console.print(f"{__logo__} Starting OpenMiao dashboard at http://{host}:{port}")
    uvicorn.run(create_app(config), host=host, port=port, log_level="info")


@app.command()
def migrate():
    """Migrate nanobot config/workspace into OpenMiao defaults."""
    import shutil
    from openmiao.config.loader import get_config_path, get_legacy_config_path, load_config, save_config

    legacy_cfg = get_legacy_config_path()
    target_cfg = get_config_path()
    if not legacy_cfg.exists():
        console.print("[yellow]No legacy ~/.nanobot/config.json found; nothing to migrate.[/yellow]")
        return

    if not target_cfg.exists():
        target_cfg.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(legacy_cfg, target_cfg)
        console.print(f"[green]✓[/green] Copied config to {target_cfg}")

    config = load_config()
    save_config(config)  # normalize and write openmiao defaults/sections
    console.print(f"[green]✓[/green] Migrated and normalized config at {target_cfg}")

    legacy_ws = Path.home() / ".nanobot" / "workspace"
    target_ws = Path.home() / ".openmiao" / "workspace"
    if legacy_ws.exists() and not target_ws.exists():
        shutil.copytree(legacy_ws, target_ws)
        console.print(f"[green]✓[/green] Copied workspace to {target_ws}")


# ============================================================================
# Status Commands
# ============================================================================


@app.command()
def status():
    """Show openmiao status."""
    from openmiao.config.loader import load_config, get_config_path

    config_path = get_config_path()
    config = load_config()
    workspace = config.workspace_path

    console.print(f"{__logo__} openmiao Status\n")

    console.print(f"Config: {config_path} {'[green]✓[/green]' if config_path.exists() else '[red]✗[/red]'}")
    console.print(f"Workspace: {workspace} {'[green]✓[/green]' if workspace.exists() else '[red]✗[/red]'}")

    if config_path.exists():
        from openmiao.providers.registry import PROVIDERS

        console.print(f"Model: {config.agents.defaults.model}")
        
        # Check API keys from registry
        for spec in PROVIDERS:
            p = getattr(config.providers, spec.name, None)
            if p is None:
                continue
            if spec.is_local:
                # Local deployments show api_base instead of api_key
                if p.api_base:
                    console.print(f"{spec.label}: [green]✓ {p.api_base}[/green]")
                else:
                    console.print(f"{spec.label}: [dim]not set[/dim]")
            else:
                has_key = bool(p.api_key)
                console.print(f"{spec.label}: {'[green]✓[/green]' if has_key else '[dim]not set[/dim]'}")


if __name__ == "__main__":
    app()
