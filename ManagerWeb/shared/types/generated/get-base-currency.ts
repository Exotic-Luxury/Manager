// Generated from ManagerServer 1.0.0+8556e79d25d2b021d2196d9eb5a00cc4c345b259.
export interface paths {
    "/api4/base-currency": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: {
            parameters: {
                query?: {
                    /** @description Name of business. If you are calling API from an extension running within IFRAME, then business does not have to be provided. Manager will automatically inject current business. This is useful when extension doesn't know business name which is typically the case. */
                    Business?: string;
                };
                header?: never;
                path?: never;
                cookie?: never;
            };
            requestBody?: never;
            responses: {
                /** @description OK */
                200: {
                    headers: {
                        [name: string]: unknown;
                    };
                    content: {
                        "application/json": components["schemas"]["BaseCurrency"];
                    };
                };
                /** @description Bad Request */
                400: {
                    headers: {
                        [name: string]: unknown;
                    };
                    content: {
                        "application/json": components["schemas"]["ErrorResponse"];
                    };
                };
                /** @description Unauthorized */
                401: {
                    headers: {
                        [name: string]: unknown;
                    };
                    content: {
                        "application/json": components["schemas"]["ErrorResponse"];
                    };
                };
                /** @description Forbidden */
                403: {
                    headers: {
                        [name: string]: unknown;
                    };
                    content: {
                        "application/json": components["schemas"]["ErrorResponse"];
                    };
                };
            };
        };
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        BaseCurrency: {
            code?: null | string;
            name?: null | string;
            prefix?: null | string;
            suffix?: null | string;
            /** Format: int32 */
            decimalPlaces?: null | number | string;
            /** Format: uuid */
            obsolete_Currency?: null | string;
            displayCode?: null | string;
            displayPrefix?: null | string;
            displaySuffix?: null | string;
            text?: null | string;
            uniqueName?: null | string;
            isBillableExpense?: boolean;
            isControlAccountForInvestments?: boolean;
            isWithholdingTaxPayablePayable?: boolean;
            isAccountsReceivable?: boolean;
            isAccountsPayable?: boolean;
            isCashAtBank?: boolean;
            isInterAccountTransfers?: boolean;
            isInventoryOnHand?: boolean;
            isControlAccountForCapitalAccounts?: boolean;
            isEmployeeClearingAccount?: boolean;
            isControlAccountForSpecialAccounts?: boolean;
            isControlAccountForFixedAssets?: boolean;
            isControlAccountForFixedAssetsAccumulatedDepreciation?: boolean;
            isControlAccountForIntangibleAssets?: boolean;
            isControlAccountForIntangibleAssetsAccumulatedAmortization?: boolean;
            hasCustomers?: boolean;
            hasInvestments?: boolean;
            hasSuppliers?: boolean;
            hasFixedAssets?: boolean;
            hasIntangibleAssets?: boolean;
            isProfitAndLossAccount?: boolean;
            hasExpenseClaimPayers?: boolean;
            taxCodeEnabled?: boolean;
            divisionEnabled?: boolean;
            projectEnabled?: boolean;
            canHaveCurrencyAmount?: boolean;
            /** Format: uuid */
            key?: string;
            /** Format: int64 */
            timestamp?: number | string;
            /** Format: uuid */
            id?: string;
        };
        ErrorResponse: {
            error?: null | string;
            message?: null | string;
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export type operations = Record<string, never>;
