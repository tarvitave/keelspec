import org.jetbrains.intellij.platform.gradle.IntelliJPlatformType
import org.jetbrains.intellij.platform.gradle.TestFrameworkType

plugins {
    id("org.jetbrains.kotlin.jvm") version "2.2.21"
    id("org.jetbrains.intellij.platform") version "2.20.1"
}

group = "com.keelspec"
version = providers.gradleProperty("pluginVersion").get()

repositories {
    mavenCentral()
    intellijPlatform {
        defaultRepositories()
    }
}

kotlin {
    jvmToolchain(21)
}

dependencies {
    intellijPlatform {
        intellijIdea(providers.gradleProperty("platformVersion"))
        testFramework(TestFrameworkType.Platform)
    }
    testImplementation("junit:junit:4.13.2")
}

intellijPlatform {
    pluginConfiguration {
        version = providers.gradleProperty("pluginVersion")
        ideaVersion {
            sinceBuild = providers.gradleProperty("sinceBuild")
            untilBuild = provider { null }
        }
        changeNotes = """
            <ul>
              <li>First release: diagnostics, completion, hover, go to declaration,
              find usages and Go to Symbol over <code>keelspec lsp</code>.</li>
              <li>Tools | KeelSpec runs <code>validate</code>, <code>build</code>,
              <code>slop</code>, <code>runs</code> and <code>ui</code> in the Run tool window.</li>
            </ul>
        """.trimIndent()
    }
    pluginVerification {
        ides {
            // The oldest supported release. JetBrains Marketplace verifies every
            // upload against current IDEs as well.
            create(IntelliJPlatformType.IntellijIdea, providers.gradleProperty("platformVersion"))
        }
    }
    publishing {
        // Set in your own shell or CI secret, never in this file.
        token = providers.environmentVariable("JETBRAINS_MARKETPLACE_TOKEN")
    }
}
