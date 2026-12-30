/**
 * The VS Code client for KeelSpec.
 *
 * There is deliberately no validation, no graph and no diagnostics logic in this
 * file. All of that is `keelspec lsp` and the `keelspec` CLI, which are the same
 * Python that CI runs. An extension that re-implemented any of it in TypeScript would
 * be a second judge, and an editor that says green while the gate says PAC-020 is
 * worse than no editor support at all.
 *
 * So this file does three things: it starts the language server, it runs the CLI's
 * own commands as tasks (so their output is the CLI's, word for word), and it tells
 * you in plain words when `keelspec` is not installed.
 */
import * as fs from 'fs';
import * as path from 'path';
import * as vscode from 'vscode';
import {
  LanguageClient,
  LanguageClientOptions,
  ServerOptions,
  State,
} from 'vscode-languageclient/node';

let client: LanguageClient | undefined;
let status: vscode.StatusBarItem | undefined;
let output: vscode.OutputChannel | undefined;

function settings() {
  return vscode.workspace.getConfiguration('keelspec');
}

function channel(): vscode.OutputChannel {
  output ??= vscode.window.createOutputChannel('KeelSpec');
  return output;
}

/** The workspace folder that holds the configured product.config.yaml, else the first. */
function projectFolder(): vscode.WorkspaceFolder | undefined {
  const folders = vscode.workspace.workspaceFolders ?? [];
  const config = settings().get<string>('config', 'product.config.yaml');
  return folders.find((f) => fs.existsSync(path.join(f.uri.fsPath, config))) ?? folders[0];
}

/** Global flags, which the CLI wants before the subcommand. */
function globalArgs(): string[] {
  const config = settings().get<string>('config', 'product.config.yaml');
  const plugin = settings().get<string>('plugin', '');
  const args: string[] = ['-c', config];
  if (plugin) {
    args.push('-p', plugin);
  }
  return args;
}

function command(): string {
  return settings().get<string>('path', 'keelspec') || 'keelspec';
}

function showInstallHelp(err: unknown): void {
  const out = channel();
  out.appendLine(`Could not start "${command()}".`);
  out.appendLine('');
  out.appendLine('The language server ships as an extra on the Python package:');
  out.appendLine('');
  out.appendLine("    pip install 'keelspec[lsp]'");
  out.appendLine('');
  out.appendLine('If it lives in a virtualenv, set keelspec.path to that absolute path,');
  out.appendLine(`for example ${path.join('.venv', 'bin', 'keelspec')}`);
  out.appendLine(`(${path.join('.venv', 'Scripts', 'keelspec.exe')} on Windows).`);
  out.appendLine('');
  out.appendLine(String(err));
  out.show();
}

function setStatus(text: string, tooltip: string, warning = false): void {
  if (!status) {
    return;
  }
  status.text = text;
  status.tooltip = tooltip;
  status.backgroundColor = warning
    ? new vscode.ThemeColor('statusBarItem.warningBackground')
    : undefined;
  status.show();
}

async function start(): Promise<void> {
  if (!settings().get<boolean>('enable', true)) {
    status?.hide();
    return;
  }
  const folder = projectFolder();
  if (!folder) {
    return;
  }

  const server: ServerOptions = {
    command: command(),
    args: [...globalArgs(), 'lsp'],
    // No `transport` on purpose: TransportKind.stdio makes the client append
    // `--stdio`, which keelspec before 1.10 rejects, and stdio is the default anyway.
    options: { cwd: folder.uri.fsPath },
  };

  // The server decides which markdown files are artifacts; any other document simply
  // gets no answers.
  const clientOptions: LanguageClientOptions = {
    documentSelector: [{ scheme: 'file', language: 'markdown' }],
    workspaceFolder: folder,
    synchronize: {
      fileEvents: vscode.workspace.createFileSystemWatcher(
        new vscode.RelativePattern(folder, '**/product.config.yaml'),
      ),
    },
    outputChannel: channel(),
  };

  client = new LanguageClient('keelspec', 'KeelSpec', server, clientOptions);
  client.onDidChangeState((event) => {
    if (event.newState === State.Running) {
      setStatus('$(check) KeelSpec', 'KeelSpec language server is running. Click for its output.');
    } else if (event.newState === State.Stopped) {
      setStatus('$(warning) KeelSpec', 'KeelSpec language server stopped. Click for its output.', true);
    }
  });

  setStatus('$(sync~spin) KeelSpec', 'Starting the KeelSpec language server');
  try {
    await client.start();
  } catch (err) {
    client = undefined;
    setStatus('$(warning) KeelSpec', 'keelspec is not installed or not on PATH', true);
    const help = 'Show how to install';
    const choice = await vscode.window.showErrorMessage(
      `KeelSpec: could not start "${command()}". Is it installed and on PATH?`,
      help,
    );
    if (choice === help) {
      showInstallHelp(err);
    }
  }
}

async function stop(): Promise<void> {
  const running = client;
  client = undefined;
  if (running) {
    try {
      await running.stop();
    } catch {
      // A server that already exited has nothing left to stop.
    }
  }
}

/**
 * Run a `keelspec` subcommand as a task. A task, not our own process handling, so
 * the output is the CLI's exactly, in a terminal you can scroll and re-run.
 */
async function runCli(name: string, args: string[]): Promise<void> {
  const folder = projectFolder();
  if (!folder) {
    vscode.window.showWarningMessage('KeelSpec: open a folder that contains product.config.yaml.');
    return;
  }
  const execution = new vscode.ProcessExecution(command(), [...globalArgs(), ...args], {
    cwd: folder.uri.fsPath,
  });
  const task = new vscode.Task(
    { type: 'keelspec', command: args[0] },
    folder,
    name,
    'keelspec',
    execution,
  );
  task.presentationOptions = { reveal: vscode.TaskRevealKind.Always, clear: true };
  await vscode.tasks.executeTask(task);
}

export async function activate(context: vscode.ExtensionContext): Promise<void> {
  status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 0);
  status.command = 'keelspec.showOutput';

  const restart = async () => {
    await stop();
    await start();
  };

  context.subscriptions.push(
    status,
    vscode.commands.registerCommand('keelspec.restart', restart),
    vscode.commands.registerCommand('keelspec.showOutput', () => channel().show()),
    vscode.commands.registerCommand('keelspec.validate', () => runCli('validate', ['validate'])),
    vscode.commands.registerCommand('keelspec.build', () => runCli('build', ['build'])),
    vscode.commands.registerCommand('keelspec.slop', () => runCli('slop signals', ['slop'])),
    vscode.commands.registerCommand('keelspec.runs', () => runCli('runs', ['runs'])),
    vscode.commands.registerCommand('keelspec.ui', () => runCli('ui', ['ui', '--open'])),
    vscode.workspace.onDidChangeConfiguration(async (event) => {
      if (event.affectsConfiguration('keelspec')) {
        await restart();
      }
    }),
  );
  await start();
}

export async function deactivate(): Promise<void> {
  await stop();
}
