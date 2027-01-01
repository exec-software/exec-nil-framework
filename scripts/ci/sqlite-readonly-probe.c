// Run on a private disposable database created by the host-probe workflow.
#include <sqlite3.h>
#include <stdio.h>

static int allow(void *context, int action, const char *a, const char *b,
                 const char *db, const char *caller) {
    (void)context; (void)action; (void)a; (void)b; (void)db; (void)caller;
    return SQLITE_OK;
}

int main(int argc, char **argv) {
    if (argc != 2 || argv[1][0] != '/') return 2;
    sqlite3 *db = NULL;
    int rc = sqlite3_initialize();
    if (rc != SQLITE_OK) return 1;
    printf("headers=%s library=%s omit_load_extension=%d\n", SQLITE_VERSION,
           sqlite3_libversion(), sqlite3_compileoption_used("OMIT_LOAD_EXTENSION"));
    rc = sqlite3_open_v2(argv[1], &db, SQLITE_OPEN_READONLY | SQLITE_OPEN_NOFOLLOW |
                        SQLITE_OPEN_PRIVATECACHE | SQLITE_OPEN_NOMUTEX, NULL);
    printf("open=%d (%s)\n", rc, sqlite3_errstr(rc));
    if (rc != SQLITE_OK) {
        if (db) sqlite3_close_v2(db);
        return 1;
    }
    int readonly = sqlite3_db_readonly(db, "main");
    int extensions = -1, trusted = -1;
    int ext_rc = sqlite3_db_config(db, SQLITE_DBCONFIG_ENABLE_LOAD_EXTENSION, 0, &extensions);
    int trust_rc = sqlite3_db_config(db, SQLITE_DBCONFIG_TRUSTED_SCHEMA, 0, &trusted);
    printf("readonly=%d extension_status=%d enabled=%d trusted_status=%d trusted=%d\n",
           readonly, ext_rc, extensions, trust_rc, trusted);
    int ok = readonly == 1 && ext_rc == SQLITE_OK && extensions == 0 &&
             trust_rc == SQLITE_OK && trusted == 0;
    const char *sql[] = {"PRAGMA query_only=ON", "PRAGMA query_only"};
    for (int i = 0; i < 2; ++i) {
        sqlite3_stmt *statement = NULL;
        rc = sqlite3_prepare_v2(db, sql[i], -1, &statement, NULL);
        printf("%s prepare=%d", sql[i], rc);
        if (rc != SQLITE_OK || !statement) {
            puts(" unavailable");
            ok = 0;
            continue;
        }
        int step = sqlite3_step(statement);
        const unsigned char *text = step == SQLITE_ROW ? sqlite3_column_text(statement, 0) : NULL;
        int value = text && text[0] == '1' && text[1] == 0;
        int finish = sqlite3_finalize(statement);
        printf(" step=%d exact_one=%d finalize=%d\n", step, value, finish);
        ok &= finish == SQLITE_OK && (i ? step == SQLITE_ROW && value == 1 : step == SQLITE_DONE);
    }
    rc = sqlite3_set_authorizer(db, allow, NULL);
    printf("authorizer=%d\n", rc);
    return sqlite3_close_v2(db) == SQLITE_OK && rc == SQLITE_OK && ok ? 0 : 1;
}
