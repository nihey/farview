# The shared library, linked with the static FreeRDP and OpenSSL from build-deps.sh.
#
#   cmake -S . -B ../.build/core -DFARVIEW_DEPS=../.build/host && cmake --build ../.build/core
cmake_minimum_required(VERSION 3.22)
project(farview C)

set(FARVIEW_DEPS "" CACHE PATH "Folder made by build-deps.sh for this target")
get_filename_component(FARVIEW_DEPS "${FARVIEW_DEPS}" ABSOLUTE BASE_DIR "${CMAKE_BINARY_DIR}")
if(NOT EXISTS "${FARVIEW_DEPS}/lib/libfreerdp3.a")
  message(FATAL_ERROR "No FreeRDP in '${FARVIEW_DEPS}'. Run build-deps.sh first.")
endif()

add_library(farview SHARED farview.c keymaps.c)
if(NOT ANDROID)
  target_sources(farview PRIVATE picture.c) # for agents
endif()
set_target_properties(farview PROPERTIES C_STANDARD 11 C_STANDARD_REQUIRED ON)
target_compile_options(farview PRIVATE -Wall -Wextra)
target_include_directories(farview PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}")
target_include_directories(farview SYSTEM PRIVATE
  "${FARVIEW_DEPS}/include/freerdp3" "${FARVIEW_DEPS}/include/winpr3")

find_package(Threads REQUIRED)
target_link_libraries(farview PRIVATE
  "${FARVIEW_DEPS}/lib/libfreerdp-client3.a"
  "${FARVIEW_DEPS}/lib/libfreerdp3.a"
  "${FARVIEW_DEPS}/lib/libwinpr3.a"
  "${FARVIEW_DEPS}/lib/libssl.a"
  "${FARVIEW_DEPS}/lib/libcrypto.a"
  Threads::Threads ${CMAKE_DL_LIBS} m)
if(ANDROID)
  target_link_libraries(farview PRIVATE log)
endif()
# Keep FreeRDP and OpenSSL private to the library.
target_link_options(farview PRIVATE "LINKER:--exclude-libs,ALL" "LINKER:--no-undefined")
