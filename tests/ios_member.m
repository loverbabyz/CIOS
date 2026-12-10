// One ephemeral URLSession in the simulated iPhone. No cookies or passwords written to files.
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#import <TargetConditionals.h>

static void emit(id value) {
    NSData *json = [NSJSONSerialization dataWithJSONObject:value options:0 error:nil];
    fwrite(json.bytes, 1, json.length, stdout);
    fputc('\n', stdout);
    fflush(stdout);
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (!TARGET_OS_SIMULATOR || argc != 2) return 2;
        int port = atoi(argv[1]);
        if (port < 1 || port > 65535) return 2;
        NSString *origin = [NSString stringWithFormat:@"http://127.0.0.1:%d", port];
        NSURLSessionConfiguration *conf = [NSURLSessionConfiguration ephemeralSessionConfiguration];
        conf.timeoutIntervalForRequest = 530;
        conf.connectionProxyDictionary = @{};
        NSURLSession *session = [NSURLSession sessionWithConfiguration:conf];
        emit(@{@"system": UIDevice.currentDevice.systemName, @"version": UIDevice.currentDevice.systemVersion,
               @"device": NSProcessInfo.processInfo.environment[@"SIMULATOR_MODEL_IDENTIFIER"] ?: @"iOS Simulator"});
        char *line = NULL;
        size_t capacity = 0;
        NSString *csrf = @"";
        ssize_t count;
        while ((count = getline(&line, &capacity, stdin)) > 0) {
            @autoreleasepool {
                NSDictionary *msg = [NSJSONSerialization JSONObjectWithData:[NSData dataWithBytes:line length:count]
                                                                     options:0 error:nil];
                NSString *path = msg[@"path"];
                if (![path hasPrefix:@"/api/"]) return 2;
                NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:[NSURL URLWithString:[origin stringByAppendingString:path]]];
                if (msg[@"body"]) {
                    request.HTTPMethod = @"POST";
                    [request setValue:@"application/json" forHTTPHeaderField:@"Content-Type"];
                    [request setValue:csrf forHTTPHeaderField:@"X-CSRFToken"];
                    [request setValue:origin forHTTPHeaderField:@"Origin"];
                    request.HTTPBody = [NSJSONSerialization dataWithJSONObject:msg[@"body"] options:0 error:nil];
                }
                dispatch_semaphore_t gate = dispatch_semaphore_create(0);
                __block NSDictionary *packet = nil;
                [[session dataTaskWithRequest:request completionHandler:^(NSData *data, NSURLResponse *res, NSError *err) {
                    id body = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
                    packet = @{@"status": @([(NSHTTPURLResponse *)res statusCode]), @"reply": body ?: @{}};
                    dispatch_semaphore_signal(gate);
                }] resume];
                dispatch_semaphore_wait(gate, DISPATCH_TIME_FOREVER);
                if (packet[@"reply"][@"csrfToken"]) csrf = packet[@"reply"][@"csrfToken"];
                emit(packet);
            }
        }
        free(line);
        [session finishTasksAndInvalidate];
    }
    return 0;
}
