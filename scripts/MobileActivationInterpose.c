#include <stdint.h>

/*
 * H944 separates "did DYLD load this dylib at all?" from the later
 * interpose/ABI question. The probe is compiled only for that one
 * diagnostic build and traps inside the dylib constructor before any
 * imported symbol is resolved.
 */
#if defined(NATIVE_H944_CONSTRUCTOR_TRAP)
__attribute__((constructor, used, noinline))
static void
native_h944_constructor_probe(void)
{
	__asm__ volatile("brk #2");
	__builtin_unreachable();
}
#endif

/*
 * Loaded only into mobileactivationd through its job EnvironmentVariables.
 * The original platform-signed executable remains unmodified.  The function
 * returns BOOL to its caller and is followed by a branch that enters
 * _main.cold.5 on false, so forcing true skips only the failed migration step.
 */
int
native_DMPerformMigrationReturningAfterPlugin(void *context __attribute__((unused)))
{
	return 1;
}

extern int DMPerformMigrationReturningAfterPlugin(void *);

typedef struct {
	const void *replacement;
	const void *replacee;
} native_interpose_t;

__attribute__((used, section("__DATA,__interpose")))
static const native_interpose_t native_dm_migration_interpose = {
	(const void *)&native_DMPerformMigrationReturningAfterPlugin,
	(const void *)&DMPerformMigrationReturningAfterPlugin,
};
