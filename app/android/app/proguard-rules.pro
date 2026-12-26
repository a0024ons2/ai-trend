# WorkManager 2.10.1 / Room: the generated database implementation is
# instantiated by class name and a no-arg constructor through reflection.
# Keep the class name and constructor in R8 full mode.
-keep class androidx.work.impl.WorkDatabase_Impl {
    <init>();
}

# WorkManager persists the worker's class name and instantiates this
# constructor by reflection, including after an app update.
-keep class com.a0024ons2.ai_trend.AutoUpdateWorker {
    public <init>(android.content.Context, androidx.work.WorkerParameters);
}
