plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}
android {
    namespace = "app.voiceagent"
    compileSdk = 34
    defaultConfig {
        applicationId = "app.voiceagent"
        minSdk = 26
        targetSdk = 34
        versionCode = 4
        versionName = "0.4.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        ndk { abiFilters += "arm64-v8a" }
    }
    buildTypes {
        release { isMinifyEnabled = false }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { compose = true }
    androidResources { noCompress += "onnx" }
    packaging { jniLibs { useLegacyPackaging = false } }
    testOptions {
        unitTests.isReturnDefaultValues = true
        // Screenshot tests render the real Compose screens on the JVM, so the resource table and
        // the merged manifest have to be on the test classpath.
        unitTests.isIncludeAndroidResources = true
        unitTests.all {
            it.systemProperty("roborazzi.test.record", "true")
            // One CPU and 2 GB here: the test JVM gets a fixed ceiling so it and the daemon fit.
            it.maxHeapSize = "480m"
        }
    }
}
dependencies {
    implementation(platform("androidx.compose:compose-bom:2024.09.00"))
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.activity:activity-compose:1.9.2")
    implementation("androidx.core:core-ktx:1.13.1")
    testImplementation("junit:junit:4.13.2")
    // Apache-2.0 clean-room implementation of the org.json API, for JVM tests only:
    // android.jar only stubs org.json, so a real implementation is needed to test config parsing.
    testImplementation("com.vaadin.external.google:android-json:0.0.20131108.vaadin1")
    // Screenshot tests: Robolectric draws with Android's own native graphics, Roborazzi writes the
    // pixels out. Both Apache-2.0, both JVM-only, so no device is needed to see a screen.
    testImplementation(platform("androidx.compose:compose-bom:2024.09.00"))
    testImplementation("androidx.compose.ui:ui-test-junit4")
    testImplementation("androidx.test:core:1.6.1")
    testImplementation("androidx.test.ext:junit:1.2.1")
    testImplementation("org.robolectric:robolectric:4.14.1")
    testImplementation("io.github.takahirom.roborazzi:roborazzi:1.26.0")
    testImplementation("io.github.takahirom.roborazzi:roborazzi-compose:1.26.0")
    debugImplementation("androidx.compose.ui:ui-test-manifest")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test:core:1.6.1")
}
