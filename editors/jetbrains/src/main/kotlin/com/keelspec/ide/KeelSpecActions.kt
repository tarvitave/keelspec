package com.keelspec.ide

import com.intellij.execution.ExecutionException
import com.intellij.execution.RunContentExecutor
import com.intellij.execution.configurations.GeneralCommandLine
import com.intellij.execution.process.KillableColoredProcessHandler
import com.intellij.execution.process.ProcessTerminatedListener
import com.intellij.notification.NotificationGroupManager
import com.intellij.notification.NotificationType
import com.intellij.openapi.actionSystem.ActionUpdateThread
import com.intellij.openapi.actionSystem.AnActionEvent
import com.intellij.openapi.project.DumbAwareAction
import com.intellij.openapi.project.Project

/**
 * Runs one `keelspec` subcommand in the Run tool window. The output is the CLI's own,
 * word for word, so what you read is what CI would print.
 */
abstract class KeelSpecCliAction(private val title: String, private vararg val args: String) : DumbAwareAction() {

    override fun getActionUpdateThread() = ActionUpdateThread.BGT

    override fun update(e: AnActionEvent) {
        val project = e.project
        e.presentation.isEnabledAndVisible = project != null && KeelSpecSettings.isKeelSpecProject(project)
    }

    override fun actionPerformed(e: AnActionEvent) {
        val project = e.project ?: return
        run(project, title, args.toList())
    }

    companion object {
        fun run(project: Project, title: String, args: List<String>) {
            val settings = KeelSpecSettings.get(project)
            val command = GeneralCommandLine(listOf(settings.executable) + settings.globalArgs() + args)
                .withWorkDirectory(project.basePath)
                .withCharset(Charsets.UTF_8)
                .withEnvironment("PYTHONIOENCODING", "utf-8")
            try {
                val handler = KillableColoredProcessHandler(command)
                ProcessTerminatedListener.attach(handler)
                RunContentExecutor(project, handler)
                    .withTitle("KeelSpec: $title")
                    .withActivateToolWindow(true)
                    .run()
            } catch (ex: ExecutionException) {
                NotificationGroupManager.getInstance()
                    .getNotificationGroup("KeelSpec")
                    .createNotification(
                        "Could not run ${settings.executable}",
                        "Install it with <code>pip install 'keelspec[lsp]'</code>, or set the " +
                            "executable in Settings | Tools | KeelSpec.<br>${ex.message ?: ""}",
                        NotificationType.ERROR,
                    )
                    .notify(project)
            }
        }
    }
}

class ValidateAction : KeelSpecCliAction("validate", "validate")
class BuildAction : KeelSpecCliAction("build", "build")
class SlopAction : KeelSpecCliAction("slop signals", "slop")
class RunsAction : KeelSpecCliAction("runs", "runs")
class UiAction : KeelSpecCliAction("approvals, runs and evidence", "ui", "--open")
