plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.zeroleak.app"
    compileSdk = 35

    defaultConfig {
        minSdk = 24
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"
    }

    buildFeatures {
        buildConfig = true
    }

    flavorDimensions += "app"
    productFlavors {
        create("customer") {
            dimension = "app"
            applicationId = "com.zeroleak.customer"
            resValue("string", "app_name", "ZeroLeak")
            buildConfigField("String", "START_URL", "\"https://zeroleak-nu.vercel.app/app\"")
            buildConfigField("String", "UA_SUFFIX", "\"ZeroLeakCustomerApp/1.0\"")
            buildConfigField("boolean", "LOCKED_TO_DESK", "false")
        }
        create("reception") {
            dimension = "app"
            applicationId = "com.zeroleak.reception"
            resValue("string", "app_name", "ZeroLeak Desk")
            buildConfigField("String", "START_URL", "\"https://zeroleak-nu.vercel.app/desk\"")
            buildConfigField("String", "UA_SUFFIX", "\"ZeroLeakReceptionApp/1.0\"")
            buildConfigField("boolean", "LOCKED_TO_DESK", "true")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
        debug {
            isDebuggable = true
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.swiperefreshlayout:swiperefreshlayout:1.1.0")
}
