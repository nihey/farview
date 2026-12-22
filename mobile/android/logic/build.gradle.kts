/** What touches, typing and pairing codes mean: plain Kotlin, tested without a phone. */
plugins {
    alias(libs.plugins.kotlin.jvm)
    alias(libs.plugins.kotlin.serialization)
}

kotlin { jvmToolchain(21) }

java { targetCompatibility = JavaVersion.VERSION_17 }

tasks.withType<org.jetbrains.kotlin.gradle.tasks.KotlinCompile>().configureEach {
    compilerOptions.jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
}

dependencies {
    api(libs.serialization)
    implementation(libs.zxing)
    testImplementation(kotlin("test"))
}

tasks.test { useJUnitPlatform() }
