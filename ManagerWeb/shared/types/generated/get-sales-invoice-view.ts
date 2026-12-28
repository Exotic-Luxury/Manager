// Generated from ManagerServer 1.0.0+8556e79d25d2b021d2196d9eb5a00cc4c345b259.
export interface paths {
    "/api4/sales-invoice-view": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: {
            parameters: {
                query?: {
                    Key?: string;
                    Referrer?: string;
                    Language?: string;
                    Handler?: string;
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
                        "application/json": components["schemas"]["TransactionView"];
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
        Business: {
            logo?: null | string;
            name?: null | string;
            address?: null | string;
            custom_fields?: null | components["schemas"]["CustomField"][];
        };
        Cell: {
            value?: unknown;
            canBeHidden?: boolean;
            text?: null | string;
            image?: components["schemas"]["Image"];
        };
        Column: {
            label?: null | string;
            align?: null | string;
            nowrap?: boolean;
            total?: boolean;
            emphasis?: boolean;
            minWidth?: boolean;
            alwaysShow?: boolean;
            /** Format: double */
            sum?: null | number | string;
            sumText?: null | string;
        };
        CustomField: {
            key?: null | string;
            label?: null | string;
            text?: null | string;
            value?: unknown;
            displayAtTheTop?: boolean;
            image?: components["schemas"]["Image"];
        };
        Emphasis: {
            text?: null | string;
            positive?: boolean;
            negative?: boolean;
        };
        ErrorResponse: {
            error?: null | string;
            message?: null | string;
        };
        Field: {
            key?: null | string;
            label?: null | string;
            text?: null | string;
            emphasis?: boolean;
        };
        Image: {
            url?: null | string;
            /** Format: int32 */
            width?: null | number | string;
            /** Format: int32 */
            height?: null | number | string;
        };
        Recipient: {
            code?: null | string;
            name?: null | string;
            address?: null | string;
            email?: null | string;
            telephone?: null | string;
        };
        Row: {
            cells?: null | components["schemas"]["Cell"][];
        };
        Table: {
            columns?: null | components["schemas"]["Column"][];
            rows?: null | components["schemas"]["Row"][];
            totals?: null | components["schemas"]["Total"][];
        };
        Total: {
            class?: null | string;
            key?: null | string;
            label?: null | string;
            text?: null | string;
            /** Format: double */
            number?: number | string;
            emphasis?: boolean;
        };
        TransactionView: {
            type?: null | string;
            /** Format: uuid */
            key?: string;
            /** Format: uuid */
            custom_theme?: null | string;
            direction?: null | string;
            title?: null | string;
            description?: null | string;
            reference?: null | string;
            emphasis?: components["schemas"]["Emphasis"];
            fields?: null | components["schemas"]["Field"][];
            custom_fields?: null | components["schemas"]["CustomField"][];
            table?: components["schemas"]["Table"];
            business?: components["schemas"]["Business"];
            recipient?: components["schemas"]["Recipient"];
            /** Format: int64 */
            timestamp?: number | string;
            footers?: null | string[];
            serviceLink?: null | string;
            legacyQrCodeForSaudiArabia?: boolean;
            emailVariables?: null | {
                [key: string]: string;
            };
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
