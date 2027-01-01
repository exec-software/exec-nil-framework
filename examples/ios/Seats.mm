// Copyright (C) 2008 - 2027 Execute Software. All rights reserved.
// SPDX-License-Identifier: MIT
#import <UIKit/UIKit.h>
#include <cstdio>
#include <cstdlib>

extern "C" int nil_mobile_main(int, const char *const *);

// The embedded runtime's default failure path stops in place. A UI application
// should terminate with a diagnostic instead of blocking its event loop.
extern "C" void __ny_host_fail(const char *message) noexcept {
    std::fputs(message ? message : "NIL runtime failure", stderr);
    std::abort();
}

@interface SeatController : UIViewController
@property(nonatomic, strong) UILabel *count;
@end

@implementation SeatController
- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = UIColor.systemGroupedBackgroundColor;

    const char *args[] = {"Seats", nullptr};
    const int available = nil_mobile_main(1, args);
    UILabel *heading = [UILabel new];
    heading.text = @"Seats available";
    heading.font = [UIFont preferredFontForTextStyle:UIFontTextStyleTitle2];
    self.count = [UILabel new];
    self.count.font = [UIFont monospacedDigitSystemFontOfSize:80 weight:UIFontWeightBold];
    self.count.textColor = UIColor.systemIndigoColor;
    self.count.text = [NSString stringWithFormat:@"%d", available];
    self.count.accessibilityIdentifier = @"availableSeats";
    UILabel *details = [UILabel new];
    details.text = @"14 rows × 12 seats · 7 held";
    details.textColor = UIColor.secondaryLabelColor;
    details.font = [UIFont preferredFontForTextStyle:UIFontTextStyleBody];

    UIStackView *stack = [[UIStackView alloc] initWithArrangedSubviews:@[heading, self.count, details]];
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    stack.axis = UILayoutConstraintAxisVertical;
    stack.alignment = UIStackViewAlignmentCenter;
    stack.spacing = 12;
    [self.view addSubview:stack];
    [NSLayoutConstraint activateConstraints:@[
        [stack.centerXAnchor constraintEqualToAnchor:self.view.centerXAnchor],
        [stack.centerYAnchor constraintEqualToAnchor:self.view.centerYAnchor]
    ]];
}

#if TARGET_OS_SIMULATOR
- (void)viewDidAppear:(BOOL)animated {
    [super viewDidAppear:animated];
    // A fresh simulator checks the displayed value, after UIKit presents it.
    NSURL *documents = [NSFileManager.defaultManager URLsForDirectory:NSDocumentDirectory
                                                           inDomains:NSUserDomainMask].firstObject;
    NSError *error = nil;
    if (![self.count.text writeToURL:[documents URLByAppendingPathComponent:@"seat-count.txt"]
                          atomically:YES encoding:NSUTF8StringEncoding error:&error]) {
        NSLog(@"Could not record the displayed seat count. %@", error);
    }
}
#endif
@end

@interface SeatScene : UIResponder <UIWindowSceneDelegate>
@property(nonatomic, strong) UIWindow *window;
@end

@implementation SeatScene
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session
                                        options:(UISceneConnectionOptions *)options {
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [SeatController new];
    [self.window makeKeyAndVisible];
}
@end

@interface SeatApp : UIResponder <UIApplicationDelegate>
@end
@implementation SeatApp
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        return UIApplicationMain(argc, argv, nil, NSStringFromClass(SeatApp.class));
    }
}
