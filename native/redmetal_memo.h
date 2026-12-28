/*
 * dev89: what a process compiled from Metal source, kept between opens of the backends (defined in redmetal_topk.m;
 * included by .m files only). Kept only with RL_METAL_MEMO=1, read at each call: the Metal test and the engine's kernel
 * self-test set it, the products do not. Without it every call compiles and is only counted
 * (redmetal_memo_compiles). A failed compilation is not kept.
 */
#pragma once

#import <Foundation/Foundation.h>
#import <Metal/Metal.h>

/* newLibraryWithSource without options; the key is the device and the whole source text */
id<MTLLibrary> redmetal_memo_library(id<MTLDevice> dev, NSString *source, NSError **err);
