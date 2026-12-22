cmake_minimum_required(VERSION 3.22)
project(farview_android C)

set(MOBILE "${CMAKE_CURRENT_SOURCE_DIR}/../../../../..")
set(TARGET_arm64-v8a android-arm64)
set(TARGET_x86_64 android-x86_64)
set(FARVIEW_DEPS "${MOBILE}/.build/${TARGET_${ANDROID_ABI}}" CACHE PATH "")
add_subdirectory("${MOBILE}/core" core)

add_library(farview_android SHARED bridge.c)
set_target_properties(farview_android PROPERTIES C_STANDARD 11 C_STANDARD_REQUIRED ON)
target_compile_options(farview_android PRIVATE -Wall -Wextra)
target_link_libraries(farview_android PRIVATE farview jnigraphics)
