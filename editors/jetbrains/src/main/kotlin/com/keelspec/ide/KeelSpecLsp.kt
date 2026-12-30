@file:Suppress("DEPRECATION")
// The LspServer* names were deprecated in 2026.1.4 in favour of LspClient*, and kept
// working. Using them lets one build serve IntelliJ 2025.3, the first unified release
// where the LSP API is free, as well as every later version.

package com.keelspec.ide

import com.intellij.execution.configurations.GeneralCommandLine
import com.intellij.openapi.project.Project
import com.intellij.openapi.vfs.VirtualFile
import com.intellij.platform.lsp.api.LspServer
import com.intellij.platform.lsp.api.LspServerSupportProvider
import com.intellij.platform.lsp.api.ProjectWideLspServerDescriptor
import com.intellij.platform.lsp.api.lsWidget.LspServerWidgetItem

/**
 * Starts `keelspec lsp` for a project that holds product.config.yaml.
 *
 * There is no validation here. Diagnostics are `keelspec validate`'s, computed by the
 * same Python CI runs, so the IDE can never say green while the gate says PAC-020.
 */
class KeelSpecLspServerSupportProvider : LspServerSupportProvider {
    override fun fileOpened(
        project: Project,
        file: VirtualFile,
        serverStarter: LspServerSupportProvider.LspServerStarter,
    ) {
        if (KeelSpecLspServerDescriptor.supports(project, file)) {
            serverStarter.ensureServerStarted(KeelSpecLspServerDescriptor(project))
        }
    }

    override fun createLspServerWidgetItem(lspServer: LspServer, currentFile: VirtualFile?) =
        LspServerWidgetItem(lspServer, currentFile, KeelSpecIcons.Logo, KeelSpecConfigurable::class.java)
}

class KeelSpecLspServerDescriptor(project: Project) : ProjectWideLspServerDescriptor(project, "KeelSpec") {

    override fun isSupportedFile(file: VirtualFile): Boolean = supports(project, file)

    override fun createCommandLine(): GeneralCommandLine {
        val settings = KeelSpecSettings.get(project)
        return GeneralCommandLine(listOf(settings.executable) + settings.globalArgs() + "lsp")
            .withWorkDirectory(project.basePath)
            .withCharset(Charsets.UTF_8)
    }

    companion object {
        /** Markdown in a KeelSpec project. The server decides which files are artifacts. */
        fun supports(project: Project, file: VirtualFile): Boolean =
            KeelSpecSettings.get(project).state.enabled &&
                file.extension.equals("md", ignoreCase = true) &&
                KeelSpecSettings.isKeelSpecProject(project)
    }
}
