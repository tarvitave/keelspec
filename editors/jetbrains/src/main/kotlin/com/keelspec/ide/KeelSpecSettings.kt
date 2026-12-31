package com.keelspec.ide

import com.intellij.openapi.components.BaseState
import com.intellij.openapi.components.Service
import com.intellij.openapi.components.SimplePersistentStateComponent
import com.intellij.openapi.components.State
import com.intellij.openapi.components.Storage
import com.intellij.openapi.components.service
import com.intellij.openapi.project.Project
import java.nio.file.Files
import java.nio.file.Path

/** Per-project settings, stored in .idea/keelspec.xml. The same four as the VS Code extension. */
class KeelSpecState : BaseState() {
    var enabled by property(true)
    var executable by string("keelspec")
    var config by string("product.config.yaml")
    var plugin by string("")
}

@Service(Service.Level.PROJECT)
@State(name = "KeelSpecSettings", storages = [Storage("keelspec.xml")])
class KeelSpecSettings : SimplePersistentStateComponent<KeelSpecState>(KeelSpecState()) {

    val executable: String get() = state.executable?.trim().takeUnless { it.isNullOrEmpty() } ?: "keelspec"
    val config: String get() = state.config?.trim().takeUnless { it.isNullOrEmpty() } ?: "product.config.yaml"
    val plugin: String get() = state.plugin?.trim().orEmpty()

    /** Global flags, which the CLI wants before the subcommand. */
    fun globalArgs(): List<String> = buildList {
        add("-c"); add(config)
        if (plugin.isNotEmpty()) { add("-p"); add(plugin) }
    }

    companion object {
        fun get(project: Project): KeelSpecSettings = project.service()

        /** True when the project holds the configured product.config.yaml. */
        fun isKeelSpecProject(project: Project): Boolean {
            val base = project.basePath ?: return false
            return Files.isRegularFile(Path.of(base).resolve(get(project).config))
        }
    }
}
