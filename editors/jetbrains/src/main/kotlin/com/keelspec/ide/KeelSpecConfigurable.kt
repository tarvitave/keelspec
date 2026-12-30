package com.keelspec.ide

import com.intellij.openapi.options.BoundConfigurable
import com.intellij.openapi.project.Project
import com.intellij.platform.lsp.api.LspServerManager
import com.intellij.ui.dsl.builder.AlignX
import com.intellij.ui.dsl.builder.bindSelected
import com.intellij.ui.dsl.builder.bindText
import com.intellij.ui.dsl.builder.panel

/** Settings | Tools | KeelSpec. */
class KeelSpecConfigurable(private val project: Project) : BoundConfigurable("KeelSpec") {

    private val state get() = KeelSpecSettings.get(project).state

    override fun createPanel() = panel {
        row {
            checkBox("Run the KeelSpec language server in this project")
                .bindSelected({ state.enabled }, { state.enabled = it })
        }
        row("Executable:") {
            textField()
                .bindText({ state.executable ?: "keelspec" }, { state.executable = it })
                .align(AlignX.FILL)
                .comment("The keelspec command. An absolute path pins a virtualenv, " +
                    "for example .venv/bin/keelspec or .venv\\Scripts\\keelspec.exe.")
        }
        row("Config:") {
            textField()
                .bindText({ state.config ?: "product.config.yaml" }, { state.config = it })
                .align(AlignX.FILL)
                .comment("Path to product.config.yaml, relative to the project root.")
        }
        row("Plugin:") {
            textField()
                .bindText({ state.plugin ?: "" }, { state.plugin = it })
                .align(AlignX.FILL)
                .comment("Project plugin module or .py file (the -p flag). Empty for none.")
        }
    }

    override fun apply() {
        super.apply()
        @Suppress("DEPRECATION")
        LspServerManager.getInstance(project)
            .stopAndRestartIfNeeded(KeelSpecLspServerSupportProvider::class.java)
    }
}
