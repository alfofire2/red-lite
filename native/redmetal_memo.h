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

/* newFunctionWithName and its compute pipeline; the key is the library object, the name and values_key, which says every
 * constant of values as "index=value", in order (both nil without constants; with constants and no key nothing is kept).
 * A function that is not in the library, without constants: nil and *err untouched. */
id<MTLComputePipelineState> redmetal_memo_pipeline(id<MTLDevice> dev, id<MTLLibrary> lib, NSString *name, MTLFunctionConstantValues *values,
                                                   NSString *values_key, NSError **err);
