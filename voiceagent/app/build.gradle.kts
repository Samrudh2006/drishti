plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}
android {
    namespace = "app.voiceagent"
    compileSdk = 34
    defaultConfig {
        applicationId = "app.drishti"
        minSdk = 26
        targetSdk = 34
        versionCode = 4
        versionName = "0.4.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        ndk { abiFilters += "arm64-v8a" }
    }
    signingConfigs {
        // The release key is the app's identity: Android only accepts an update signed by the
        // same key, so it is not in this repository and never will be. It is read from the
        // environment, which CI fills from repository secrets, so a checkout with no secrets
        // still builds - it just produces an unsigned release, which is what a fork gets.
        create("release") {
            val storePath = System.getenv("DRISHTI_KEYSTORE_PATH")
            if (!storePath.isNullOrBlank()) {
                storeFile = file(storePath)
                storePassword = System.getenv("DRISHTI_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("DRISHTI_KEY_ALIAS")
                keyPassword = System.getenv("DRISHTI_KEYSTORE_PASSWORD")
                // v1 as well as v2/v3: the v1 certificate is the one a person can read out of
                // the APK with keytool and check against the fingerprint they were given.
                enableV1Signing = true
                enableV2Signing = true
                enableV3Signing = true
            }
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            val release = signingConfigs.findByName("release")
            if (release?.storeFile != null) {
                signingConfig = release
            }
        }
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
