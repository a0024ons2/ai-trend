plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// Release signing is local only. Do not commit credentials or a keystore.
val releasePassword = providers.environmentVariable("AI_TREND_RELEASE_PASSWORD").orNull
val releaseStorePath = providers.environmentVariable("AI_TREND_RELEASE_KEYSTORE").orNull
val releaseStore = releaseStorePath?.let { file(it) }
val signingReady = !releasePassword.isNullOrEmpty() && releaseStore?.isFile == true

android {
    namespace = "com.a0024ons2.ai_trend"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        // TODO: Specify your own unique Application ID (https://developer.android.com/studio/build/application-id.html).
        applicationId = "com.a0024ons2.ai_trend"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        minSdk = 29
        targetSdk = flutter.targetSdkVersion
        // Uses the version code from pubspec.yaml. When using split APKs, 1000 * ABI_VERSION
        // is added automatically by Flutter. (https://developer.android.com/studio/build/configure-apk-splits#configure-APK-versions)
        // You can force using the value of versionCode by specifying the `-P force-version-code-ignoring-abi=true`
        // flag during build.
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    signingConfigs {
        create("release") {
            // Deliberately incomplete when local credentials are absent.
            // Debug builds remain available; release packaging must not use a debug key.
            storeFile = releaseStore
            storeType = "PKCS12"
            storePassword = releasePassword
            keyAlias = "ai-trend"
            keyPassword = releasePassword
        }
    }

    buildTypes {
        release {
            signingConfig = signingConfigs.getByName("release")
            // WorkManager / Room instantiate generated classes through reflection.
            proguardFiles("proguard-rules.pro")
        }
    }
}

// Prevent release APK/AAB production without explicit local signing credentials.
val requireReleaseSigning = tasks.register("requireAiTrendReleaseSigning") {
    doLast {
        check(signingReady) {
            "Release signing credentials missing. Run tools/build-release.ps1."
        }
    }
}
tasks.configureEach {
    if (name in setOf(
            "validateSigningRelease", "packageRelease", "packageReleaseBundle",
            "signReleaseBundle", "assembleRelease", "bundleRelease"
        )) {
        dependsOn(requireReleaseSigning)
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}


dependencies {
    implementation("androidx.work:work-runtime:2.10.1")
    testImplementation("junit:junit:4.13.2")
}
